"""Registry of outside systems and the checks that say whether they answer.

PRD 52's point: a dead API key or a missing disk should be a coloured tile, not
a traceback found weeks later in a script that ran at 3am.  This module lives
outside ``app`` so tests and future tools can ask the same questions without
importing FastAPI.

Every check is a read-only probe with a two-second budget.  Checks never send
mail, authenticate, or mutate a remote system; they open a socket, read a
health endpoint, stat a path, or inspect configuration *presence*.  The one
write in this module is :func:`record_test_all`, which appends a single
``runs`` row for a Test all pass.

States are fixed: ``connected``, ``needs_attention``, ``broken``,
``not_configured``, ``retired``, ``manual`` and ``not_ours``.  A fixed state is
for rows that will never answer a network probe: the screens they point at are
retired, somebody else's, or done by hand.  Declaring them is how they stop
looking like failures.
"""

from __future__ import annotations

import importlib.util
import json
import os
import queue
import smtplib
import socket
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Mapping, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]

#: Every check gets this many seconds.  Test all runs them in parallel, so a
#: dead network costs the page one timeout, not sixteen.
CHECK_TIMEOUT = 2.0

#: GET /settings/integrations reuses the last pass for this long; Test all and
#: a single tile test always force fresh probes.
CACHE_SECONDS = 60.0

STATES = (
    "connected",
    "needs_attention",
    "broken",
    "not_configured",
    "retired",
    "manual",
    "not_ours",
)

#: The design's categories, in the order the mockup fixes them.
CATEGORIES = (
    "Email",
    "Money",
    "Publishing & recruiting",
    "Data",
    "Local AI",
    "Not wired up",
)

#: Where the model files live when the external disk is mounted.
DEFAULT_LLM_MODEL_DIR = "/media/microshak/Data2"

#: email-monitor's config defaults to ``email_monitor/kb`` (see its config.py);
#: the same directory is missing in the systems review.
DEFAULT_EMAIL_MONITOR_KB = REPO_ROOT / "email_monitor" / "kb"

CheckFn = Callable[[], "tuple[str, str]"]


@dataclass(frozen=True)
class CheckResult:
    """One probe's answer: a state, a short human detail and its timing."""

    state: str
    detail: str = ""
    elapsed_ms: int = 0
    timed_out: bool = False

    def __post_init__(self) -> None:
        if self.state not in STATES:
            raise ValueError(f"unknown integration state: {self.state!r}")

    def __iter__(self):
        """Allow ``state, detail = result`` as well as attribute access."""
        yield self.state
        yield self.detail


@dataclass(frozen=True)
class Integration:
    """One outside system, what it needs, and how to check whether it answers.

    ``check()`` always returns ``(state, detail)``.  A deliberately fixed state
    (retired, manual, not ours) is still a check; see :func:`fixed_state`.
    """

    key: str
    name: str
    category: str
    purpose: str
    needs: tuple[tuple[str, str], ...]
    check: CheckFn
    icon: str = "◇"
    tone: str = "slate"
    action: str = "Test connection"

    def __post_init__(self) -> None:
        if not self.key or not self.key.replace("_", "").isalnum():
            raise ValueError(f"integration key is not a slug: {self.key!r}")
        if self.category not in CATEGORIES:
            raise ValueError(
                f"{self.key}: category {self.category!r} is not in CATEGORIES"
            )
        if not callable(self.check):
            raise ValueError(f"{self.key}: check must be callable")


@dataclass(frozen=True)
class Summary:
    """Counts per state for one pass; the stat row reads the first four."""

    total: int = 0
    connected: int = 0
    needs_attention: int = 0
    broken: int = 0
    not_configured: int = 0
    retired: int = 0
    manual: int = 0
    not_ours: int = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "total": self.total,
            "connected": self.connected,
            "needs_attention": self.needs_attention,
            "broken": self.broken,
            "not_configured": self.not_configured,
            "retired": self.retired,
            "manual": self.manual,
            "not_ours": self.not_ours,
        }


# ---------------------------------------------------------------------------
# Checks.  Each one is read-only and returns (state, detail).
# ---------------------------------------------------------------------------


def _milliseconds(started: float) -> int:
    return max(0, int(round((time.perf_counter() - started) * 1000)))


def _http_get(url: str) -> tuple[int, bytes]:
    """GET *url* and return its status and a small body, 401 included.

    ``urlopen`` raises ``HTTPError`` for 4xx/5xx; those are answers, not
    exceptions, so they come back as a status.  Connection failures still
    raise and are turned into a ``broken`` result by the caller wrapper.
    """
    request = urllib.request.Request(
        url, headers={"User-Agent": "sgc-console/1.0"}
    )
    try:
        with urllib.request.urlopen(request, timeout=CHECK_TIMEOUT) as response:
            return int(response.status), response.read(2048)
    except urllib.error.HTTPError as exc:
        try:
            return int(exc.code), exc.read(512)
        finally:
            exc.close()


def check_smtp() -> tuple[str, str]:
    """TCP connect plus EHLO on smtp.gmail.com:587; no authentication."""
    client = None
    try:
        client = smtplib.SMTP("smtp.gmail.com", 587, timeout=CHECK_TIMEOUT)
        code, _message = client.ehlo()
        if 200 <= int(code) < 300:
            return "connected", f"EHLO {code} — no auth attempted"
        return "broken", f"EHLO returned {code}"
    finally:
        if client is not None:
            try:
                client.quit()
            except (OSError, smtplib.SMTPException):
                pass


def check_imap() -> tuple[str, str]:
    """TCP connect to imap.gmail.com:993; the token is not used or read."""
    with socket.create_connection(("imap.gmail.com", 993), timeout=CHECK_TIMEOUT):
        return "connected", "TCP imap.gmail.com:993 reachable"


def check_mongo() -> tuple[str, str]:
    """Run the kernel's ping against the configured database."""
    from sgc.db import ping

    result = ping()
    if result["ok"]:
        return (
            "connected",
            f"mongod {result['version']} · {result['collections']} collections",
        )
    return "broken", str(result["error"] or "ping failed")


def check_chrome() -> tuple[str, str]:
    """Ask Chrome's CDP endpoint for its version."""
    status, body = _http_get("http://127.0.0.1:9222/json/version")
    if status != 200:
        return "broken", f"HTTP {status} from 127.0.0.1:9222/json/version"
    try:
        payload = json.loads(body.decode("utf-8", "replace"))
    except (TypeError, ValueError):
        payload = {}
    browser = str(payload.get("Browser") or "Chrome")
    return "connected", f"{browser} answered on :9222"


def check_searxng() -> tuple[str, str]:
    """The local search container's root page."""
    status, _body = _http_get("http://127.0.0.1:8888/")
    if status == 200:
        return "connected", "HTTP 200 from 127.0.0.1:8888"
    return "broken", f"HTTP {status} from 127.0.0.1:8888"


def check_vision() -> tuple[str, str]:
    """The keyed vision container's health endpoint.

    A 401 means the service is up and enforcing the key while clients still
    send ``not-needed`` — the systems review calls that needs_attention, not
    broken.
    """
    status, _body = _http_get("http://127.0.0.1:8080/health")
    if status in (401, 403):
        return (
            "needs_attention",
            "requires an API key; clients send not-needed",
        )
    if status == 200:
        return "connected", "HTTP 200 from 127.0.0.1:8080/health"
    return "broken", f"HTTP {status} from 127.0.0.1:8080/health"


def llm_model_dir() -> Path:
    """The model directory, overridable so tests never touch the real disk."""
    raw = os.environ.get("SGC_LLM_MODEL_DIR") or DEFAULT_LLM_MODEL_DIR
    return Path(raw).expanduser()


def check_llm() -> tuple[str, str]:
    """Stat the model path; a missing directory names the path in the detail."""
    path = llm_model_dir()
    if path.is_dir():
        return "connected", f"model directory present: {path}"
    return "broken", f"model directory not found: {path}"


def email_monitor_kb_dir() -> Path:
    """email-monitor's knowledge base, overridable for tests."""
    raw = os.environ.get("SGC_EMAIL_MONITOR_KB")
    return Path(raw).expanduser() if raw else DEFAULT_EMAIL_MONITOR_KB


def check_email_monitor() -> tuple[str, str]:
    """The kb/ directory exists and has files for the classifier to retrieve."""
    path = email_monitor_kb_dir()
    if not path.is_dir():
        return "broken", f"kb/ directory missing: {path}"
    count = sum(1 for candidate in path.rglob("*") if candidate.is_file())
    if count == 0:
        return "broken", f"kb/ directory has no files: {path}"
    return "connected", f"kb/ has {count} files"


def check_linkedin() -> tuple[str, str]:
    """The LinkedIn poster imports selenium; the console process must see it."""
    if importlib.util.find_spec("selenium") is not None:
        return "connected", "selenium is installed"
    return "broken", "selenium is not installed"


def _present(names: tuple[str, ...]) -> list[str]:
    """Environment variable names that are set; values are never read out."""
    return [name for name in names if os.environ.get(name, "").strip()]


def check_givebutter() -> tuple[str, str]:
    """Configuration presence only: no API call and no key value rendered."""
    present = _present(("GIVEBUTTER_API_KEY",))
    if present:
        return "connected", "GIVEBUTTER_API_KEY is present (not validated)"
    return "not_configured", "no API key set — gifts arrive by CSV"


def check_telegram() -> tuple[str, str]:
    """Configuration presence for telegram-mcp's bot token and chat."""
    names = ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")
    present = _present(names)
    missing = [name for name in names if name not in present]
    if not missing:
        return "connected", "bot token and chat id present (not sent)"
    return "not_configured", f"missing {', '.join(missing)}"


def check_microsoft_graph() -> tuple[str, str]:
    """Configuration presence only: tenant plus client secret."""
    names = ("GRAPH_TENANT_ID", "GRAPH_CLIENT_SECRET")
    present = _present(names)
    missing = [name for name in names if name not in present]
    if not missing:
        return (
            "connected",
            "tenant and client secret present (not validated)",
        )
    return "not_configured", f"missing {', '.join(missing)}"


def fixed_state(state: str, detail: str) -> CheckFn:
    """A check for a row that is deliberately retired, manual or not ours.

    The row still answers with ``(state, detail)`` like every other check, but
    the answer is a declaration, not a probe: nothing will ever make these
    green, so they are marked instead of failing forever.
    """
    if state not in ("retired", "manual", "not_ours"):
        raise ValueError(f"fixed_state only accepts deliberate states: {state!r}")

    def check() -> tuple[str, str]:
        return state, detail

    return check


# ---------------------------------------------------------------------------
# The registry: sixteen rows, six categories, in the design's order.
# ---------------------------------------------------------------------------

REGISTRY: tuple[Integration, ...] = (
    Integration(
        key="gmail_smtp",
        name="Gmail SMTP",
        category="Email",
        purpose="All outbound mail",
        needs=(
            ("auth", "app password, per profile"),
            ("config", ".env profile files"),
            ("secret", "plain-text .env, public repo"),
        ),
        check=check_smtp,
        icon="G",
        tone="green",
    ),
    Integration(
        key="gmail_imap",
        name="Gmail inbox (IMAP)",
        category="Email",
        purpose="Replies are read from here by the reply classifier",
        needs=(
            ("auth", "OAuth token, no refresh path"),
            ("secret", "plain-text .env, public repo"),
        ),
        check=check_imap,
        icon="G",
        tone="amber",
    ),
    Integration(
        key="email_monitor",
        name="email-monitor",
        category="Email",
        purpose="Classifies replies and drafts an answer",
        needs=(("needs", "kb/ directory"), ("index", "file count from the check")),
        check=check_email_monitor,
        icon="✉",
        tone="red",
    ),
    Integration(
        key="givebutter",
        name="GiveButter",
        category="Money",
        purpose="Donations platform and the donate link",
        needs=(
            ("auth", "API key"),
            ("sync", "gifts arrive by CSV"),
            ("secret", "plain-text .env, public repo"),
        ),
        check=check_givebutter,
        icon="◈",
        tone="slate",
        action="Check configuration",
    ),
    Integration(
        key="google_sheets",
        name="Google Sheets",
        category="Money",
        purpose="Where every audience lived until the Mongo migration",
        needs=(("replaced by", "Mongo lists"), ("retired", "2026-12-05")),
        check=fixed_state(
            "retired", "retired 2026-12-05; Mongo is the only source now"
        ),
        icon="▤",
        tone="slate",
        action="Check status",
    ),
    Integration(
        key="chrome_cdp",
        name="Chrome (CDP)",
        category="Publishing & recruiting",
        purpose="Real browser for listings, grant forms and portals",
        needs=(("auth", "persistent profile"), ("port", "127.0.0.1:9222")),
        check=check_chrome,
        icon="◉",
        tone="green",
    ),
    Integration(
        key="wordpress",
        name="WordPress",
        category="Publishing & recruiting",
        purpose="The public site and the event pages",
        needs=(("owner", "another volunteer"), ("access", "read-only")),
        check=fixed_state("not_ours", "read-only; another volunteer owns the site"),
        icon="◧",
        tone="slate",
        action="Check status",
    ),
    Integration(
        key="community_channels",
        name="Reddit · Meetup · Discord",
        category="Publishing & recruiting",
        purpose="Community posting across the channels this console tracks",
        needs=(("auth", "none — no APIs"), ("mode", "manual, post by hand")),
        check=fixed_state("manual", "no APIs; the channel screen gives the steps"),
        icon="◍",
        tone="amber",
        action="Check status",
    ),
    Integration(
        key="mongodb",
        name="MongoDB (sgc)",
        category="Data",
        purpose="The kernel — every list, person and send lives here",
        needs=(("host", "local mongod"), ("auth", "none, bound to loopback")),
        check=check_mongo,
        icon="▦",
        tone="green",
    ),
    Integration(
        key="irs_eo",
        name="IRS Exempt Organizations",
        category="Data",
        purpose="Source of the nonprofit roster",
        needs=(("mode", "annual bulk file"), ("import", "by hand")),
        check=fixed_state("manual", "annual bulk file, imported by hand"),
        icon="▦",
        tone="slate",
        action="Check status",
    ),
    Integration(
        key="stackshak_llm",
        name="StackShak LLM",
        category="Local AI",
        purpose="Text generation for drafts and summaries",
        needs=(("model", DEFAULT_LLM_MODEL_DIR), ("state", "external disk")),
        check=check_llm,
        icon="◇",
        tone="red",
    ),
    Integration(
        key="vision",
        name="Vision (:8080)",
        category="Local AI",
        purpose="Screenshots, PDFs and OCR",
        needs=(
            ("auth", "API key required"),
            ("clients", "send not-needed"),
            ("secret", "plain-text .env, public repo"),
        ),
        check=check_vision,
        icon="◉",
        tone="amber",
    ),
    Integration(
        key="searxng",
        name="SearXNG (:8888)",
        category="Local AI",
        purpose="Web search for research jobs",
        needs=(("host", "local container"), ("auth", "none needed")),
        check=check_searxng,
        icon="◎",
        tone="green",
    ),
    Integration(
        key="telegram",
        name="Telegram",
        category="Local AI",
        purpose="Notifications and quick capture",
        needs=(
            ("auth", "bot token via telegram-mcp"),
            ("chat", "bound at startup"),
            ("secret", "plain-text .env, public repo"),
        ),
        check=check_telegram,
        icon="✈",
        tone="green",
        action="Check configuration",
    ),
    Integration(
        key="microsoft_graph",
        name="Microsoft Graph",
        category="Not wired up",
        purpose="Fundraising mail service — 365 sending",
        needs=(
            ("auth", "tenant + client secret"),
            ("present", "configuration only"),
            ("secret", "plain-text .env, public repo"),
        ),
        check=check_microsoft_graph,
        icon="▦",
        tone="slate",
        action="Check configuration",
    ),
    Integration(
        key="linkedin",
        name="LinkedIn",
        category="Not wired up",
        purpose="Posting and outreach automation",
        needs=(("needs", "selenium"), ("mode", "browser automation")),
        check=check_linkedin,
        icon="◍",
        tone="red",
        action="Check install",
    ),
)


def registry() -> tuple[Integration, ...]:
    """Return the current registry; tests replace ``REGISTRY`` wholesale."""
    return REGISTRY


def get(key: str) -> Optional[Integration]:
    """Return one integration by key, or ``None``."""
    for integration in registry():
        if integration.key == key:
            return integration
    return None


# ---------------------------------------------------------------------------
# Running checks with a hard timeout.
# ---------------------------------------------------------------------------


def _invoke(check: CheckFn) -> CheckResult:
    """Call one check and normalise its answer; never raise to the page."""
    started = time.perf_counter()
    try:
        raw = check()
    except Exception as exc:  # a probe failure is a state, not a traceback
        return CheckResult(
            "broken", f"{type(exc).__name__}: {exc}", _milliseconds(started)
        )
    if not isinstance(raw, tuple) or len(raw) != 2:
        return CheckResult(
            "broken", "check returned an invalid result", _milliseconds(started)
        )
    state, detail = raw
    if state not in STATES:
        return CheckResult(
            "broken",
            f"check returned an unknown state: {state!r}",
            _milliseconds(started),
        )
    return CheckResult(str(state), str(detail), _milliseconds(started))


def _wait_for(check: CheckFn, timeout: float) -> CheckResult:
    """Run one check in a daemon thread and stop waiting at *timeout*."""
    box: queue.Queue = queue.Queue(maxsize=1)

    def run() -> None:
        box.put(_invoke(check))

    thread = threading.Thread(target=run, daemon=True, name="sgc-integration-check")
    started = time.perf_counter()
    thread.start()
    try:
        return box.get(timeout=timeout)
    except queue.Empty:
        return CheckResult(
            "broken",
            f"timed out after {timeout:g}s",
            _milliseconds(started),
            timed_out=True,
        )


def run_check(
    integration: Integration, *, timeout: float = CHECK_TIMEOUT
) -> CheckResult:
    """Run one integration's check with a hard timeout."""
    return _wait_for(integration.check, timeout)


def run_all(
    integrations: Optional[Iterable[Integration]] = None,
    *,
    timeout: float = CHECK_TIMEOUT,
) -> dict[str, CheckResult]:
    """Run every check in parallel with one shared deadline.

    Because the probes start together, the whole pass costs about one
    two-second timeout even when every system is down.
    Unfinished probes are reported ``broken`` with ``timed_out`` set, and the
    worker threads are daemons so a hung check cannot hold the process open.
    """
    items = list(registry() if integrations is None else integrations)
    started = time.perf_counter()
    results: dict[str, CheckResult] = {}
    box: queue.Queue = queue.Queue()

    def run(integration: Integration) -> None:
        box.put((integration.key, _invoke(integration.check)))

    for integration in items:
        threading.Thread(
            target=run,
            args=(integration,),
            daemon=True,
            name=f"sgc-check-{integration.key}",
        ).start()

    deadline = started + timeout
    while len(results) < len(items):
        remaining = deadline - time.perf_counter()
        if remaining <= 0:
            break
        try:
            key, result = box.get(timeout=remaining)
        except queue.Empty:
            break
        results[key] = result

    for integration in items:
        if integration.key not in results:
            results[integration.key] = CheckResult(
                "broken",
                f"timed out after {timeout:g}s",
                _milliseconds(started),
                timed_out=True,
            )
    return {integration.key: results[integration.key] for integration in items}


def summarize(results: Mapping[str, CheckResult]) -> Summary:
    """Count a pass by state; the four stat cards read only four of them."""
    counts = {state: 0 for state in STATES}
    for result in results.values():
        counts[result.state] += 1
    return Summary(total=len(results), **counts)


# ---------------------------------------------------------------------------
# The last pass, so the sidebar badge does not re-probe every screen.
# ---------------------------------------------------------------------------

_CACHE_LOCK = threading.Lock()
_CACHE: Optional[tuple[float, dict[str, CheckResult]]] = None


def remember(results: Mapping[str, CheckResult]) -> None:
    """Store the last pass for the GET cache and the nav badge."""
    global _CACHE
    with _CACHE_LOCK:
        _CACHE = (time.monotonic(), dict(results))


def clear_cache() -> None:
    """Forget the last pass (tests, and a future manual refresh)."""
    global _CACHE
    with _CACHE_LOCK:
        _CACHE = None


def cached_results(
    max_age: float = CACHE_SECONDS,
) -> Optional[dict[str, CheckResult]]:
    """Return the last pass if it is younger than *max_age*, else ``None``."""
    with _CACHE_LOCK:
        cached = _CACHE
    if cached is None:
        return None
    at, results = cached
    if time.monotonic() - at > max_age:
        return None
    return dict(results)


def last_broken_count() -> Optional[int]:
    """The broken count from the last pass, or ``None`` before any pass.

    ``None`` is deliberate: a fresh process has no honest number to show, so
    the badge stays absent rather than inventing one from a hand-written table.
    """
    with _CACHE_LOCK:
        cached = _CACHE
    if cached is None:
        return None
    return summarize(cached[1]).broken


# ---------------------------------------------------------------------------
# One runs row per Test all.  The write is bounded so a dead database cannot
# make Test all exceed its five-second budget.
# ---------------------------------------------------------------------------


def record_test_all(
    results: Mapping[str, CheckResult], *, timeout: float = CHECK_TIMEOUT
) -> Optional[str]:
    """Write one ``runs`` row for this pass and return its id, or ``None``.

    The row uses the existing ``report`` run kind (``sgc/enums.py`` is not
    changed) and carries ``params.source = settings/integrations`` so the run
    log can tell integration passes from other reports.
    """
    summary = summarize(results)
    status = "ok" if summary.broken == 0 else "partial"
    params = {"source": "settings/integrations", "checks": summary.total}
    counts = summary.as_dict()
    box: queue.Queue = queue.Queue(maxsize=1)

    def write() -> None:
        try:
            from sgc.repo.runs import finish_run, start_run

            run_id = start_run("report", params)
            finish_run(run_id, status, counts=counts)
            box.put(str(run_id))
        except Exception:
            box.put(None)

    thread = threading.Thread(target=write, daemon=True, name="sgc-integration-run")
    thread.start()
    try:
        return box.get(timeout=timeout)
    except queue.Empty:
        return None
