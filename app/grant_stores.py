"""The grants calendar's store and its view models (PRD 50).

The screen's decisions live here as pure functions so the route, the templates
and the offline tests all use the same rules:

* tiles are grouped by the **month** of ``due_date``, chronologically;
* the current month is marked ``now``;
* days remaining are shown in amber inside seven days, and an unfinished row
  past its due date is *computed* overdue — never written on a page render;
* a **report** is an obligation, not an application: its action is
  ``Open report`` and it never offers ``Fill form``;
* a grant with no ``url`` shows a disabled ``Fill form`` and the reason.

``GrantsStore`` is the only part that talks to Mongo; the route tests replace it
with an in-memory fake.
"""

from __future__ import annotations

from collections import OrderedDict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional

from app.channel_stores import iso, step_view
from sgc.config import REPO_ROOT
from sgc.grants import fill as fill_lib
from sgc.repo import grants as grants_repo
from sgc.repo import runs as runs_repo
from sgc.repo import settings as settings_repo

#: Where ``settings.grant_profile`` lives and the long answers it stores.
PROFILE_KEY = "grant_profile"
PROFILE_TEXT_FIELDS = ("mission", "narrative", "budget", "outcomes")

#: The document library: the files the profile may attach to a form.
GRANTS_DOC_DIR = REPO_ROOT / "Fundraising" / "grants"

DEFAULT_PROFILE: dict[str, Any] = {
    "mission": "",
    "narrative": "",
    "budget": "",
    "outcomes": "",
    "documents": [],
}

#: ``settings.grant_profile`` documents are stored relative to the repo root.
DOCUMENT_ROOT = REPO_ROOT

STATUS_LABELS: dict[str, str] = {
    "draft": "not started",
    "filling": "filling",
    "ready": "ready to submit",
    "submitted": "submitted",
    "awarded": "awarded",
    "declined": "declined",
    "overdue": "overdue",
    "report_due": "report due",
    "reported": "reported",
}

STATUS_TONES: dict[str, str] = {
    "draft": "new",
    "filling": "blue",
    "ready": "amber",
    "submitted": "blue",
    "awarded": "green",
    "declined": "new",
    "overdue": "red",
    "report_due": "amber",
    "reported": "green",
}

#: ``.ltile`` modifier classes that already exist in console.css.
TILE_CLASSES: dict[str, str] = {
    "filling": "running",
    "ready": "waiting",
    "overdue": "overdue",
}

#: Inline icon colours copied from the mockup plus the design's red tone.
ICON_STYLES: dict[str, str] = {
    "new": "background:#223144;border:1px solid #30455f;color:#abbbce",
    "blue": "background:#10243f;border:1px solid #22456f;color:#8bb8f0",
    "amber": "background:#33280c;border:1px solid #5e4a15;color:#e8c274",
    "green": "background:#0b2f22;border:1px solid #1c5c45;color:#63e0ae",
    "red": "background:#3a1519;border:1px solid #6d2229;color:#f0929c",
}

#: The segmented filter above the months, in the mockup's order.
FILTERS: tuple[tuple[str, str], ...] = (
    ("all", "All"),
    ("applications", "Applications"),
    ("reports", "Reports"),
    ("due", "Due this month"),
)

#: Stored statuses after which the calendar stops asking for anything.
FINISHED_STATUSES = ("submitted", "awarded", "reported", "declined")

#: The tile's chip and the run log share these tones.
RUN_TONES: dict[str, str] = {
    "ready": "good",
    "failed": "warn",
    "needs_human": "warn",
}


def today() -> date:
    """The calendar's "now"; the offline tests monkeypatch this."""
    return date.today()


# ---------------------------------------------------------------------------
# Small renderers
# ---------------------------------------------------------------------------


def money(amount: Any) -> str:
    """``$15,000`` for a stored amount, ``""`` when it is not recorded."""
    if amount in (None, ""):
        return ""
    try:
        return f"${int(amount):,}"
    except (TypeError, ValueError):
        return ""


def due_date_of(row: Mapping[str, Any]) -> Optional[date]:
    return grants_repo.due_date_of(row)


def month_key(row: Mapping[str, Any]) -> str:
    due = due_date_of(row)
    return due.strftime("%Y-%m") if due else "unknown"


def month_label(key: str) -> str:
    if key == "unknown":
        return "No due date"
    try:
        return datetime.strptime(key, "%Y-%m").strftime("%B %Y")
    except ValueError:
        return key


def days_left(row: Mapping[str, Any], now: date) -> Optional[int]:
    due = due_date_of(row)
    return (due - now).days if due else None


def relative_days(days: Optional[int]) -> str:
    """``2 days left`` / ``due today`` / ``3 days overdue``; ``""`` beyond a week."""
    if days is None:
        return ""
    if days < 0:
        count = abs(days)
        return f"{count} day{'s' if count != 1 else ''} overdue"
    if days == 0:
        return "due today"
    if days <= 7:
        return f"{days} day{'s' if days != 1 else ''} left"
    return ""


def due_label(row: Mapping[str, Any], now: date) -> str:
    """``15 Dec``, extended with the days remaining inside seven days."""
    due = due_date_of(row)
    if due is None:
        return ""
    base = f"{due.day} {due.strftime('%b')}"
    relative = relative_days(days_left(row, now))
    return f"{base} · {relative}" if relative else base


def _plural(count: int, singular: str, plural: str = "") -> str:
    return f"{count} {singular if count == 1 else (plural or singular + 's')}"


def requirements(row: Mapping[str, Any]) -> str:
    """The tile's ``12 fields · 1 doc`` line, without inventing numbers."""
    fields = len(row.get("required_fields") or [])
    docs = len(row.get("required_docs") or [])
    if str(row.get("kind") or "application") == "report":
        bits = []
        if fields:
            bits.append(_plural(fields, "section"))
        if docs:
            bits.append(_plural(docs, "doc"))
        return " · ".join(bits) or "reporting obligation"
    if not fields and not docs:
        return "no fields recorded yet"
    return f"{_plural(fields, 'field')} · {_plural(docs, 'doc')}"


def status_label(status: str) -> str:
    return STATUS_LABELS.get(status, status)


def status_tone(status: str) -> str:
    return STATUS_TONES.get(status, "new")


def action_for(row: Mapping[str, Any]) -> dict[str, Any]:
    """The one action a tile offers; reports are never a ``Fill form``."""
    slug = str(row.get("slug") or "")
    if str(row.get("kind") or "application") == "report":
        return {
            "kind": "link",
            "label": "Open report",
            "style": "",
            "href": f"/money/grants/{slug}",
        }
    stored = str(row.get("status") or "draft")
    if stored in FINISHED_STATUSES:
        label = {
            "submitted": "Submitted",
            "awarded": "Awarded",
            "declined": "Declined",
            "reported": "Reported",
        }[stored]
        return {
            "kind": "none",
            "label": label,
            "style": "",
            "href": "",
            "title": f"This grant is {status_label(stored)}; it has no form to fill.",
        }
    url = str(row.get("url") or "").strip()
    if not url:
        return {
            "kind": "none",
            "label": "Fill form",
            "style": "primary",
            "href": "",
            "title": "no form URL recorded",
            "reason": "no form URL recorded",
        }
    return {
        "kind": "fill",
        "label": "Fill form",
        "style": "primary",
        "href": f"/money/grants/{slug}/fill",
    }


# ---------------------------------------------------------------------------
# Tiles and months
# ---------------------------------------------------------------------------


def tile_view(row: Mapping[str, Any], now: date) -> dict[str, Any]:
    """One grant as the grid tile renders it."""
    status = grants_repo.effective_status(row, now)
    tone = status_tone(status)
    days = days_left(row, now)
    funder = str(row.get("funder") or row.get("slug") or "")
    initial = (funder.strip()[:1] or "·").upper()
    return {
        "slug": str(row.get("slug") or ""),
        "funder": funder,
        "purpose": str(row.get("purpose") or ""),
        "kind": str(row.get("kind") or "application"),
        "amount": row.get("amount"),
        "amount_label": money(row.get("amount")),
        "url": str(row.get("url") or ""),
        "status": status,
        "stored_status": str(row.get("status") or "draft"),
        "label": status_label(status),
        "tone": tone,
        "css": TILE_CLASSES.get(status, ""),
        "icon": initial,
        "icon_style": ICON_STYLES.get(tone, ICON_STYLES["new"]),
        "due": due_date_of(row),
        "due_label": due_label(row, now),
        "due_title": (
            due_date_of(row).isoformat() if due_date_of(row) is not None else ""
        ),
        "days": days,
        "hot": days is not None and 0 <= days <= 7,
        "overdue": status == "overdue",
        "req": requirements(row),
        "action": action_for(row),
    }


def build_months(
    rows: Iterable[Mapping[str, Any]], now: Optional[date] = None
) -> list[dict[str, Any]]:
    """The tile board: one group per ``YYYY-MM`` of ``due_date``, oldest first."""
    now = now or today()
    ordered = sorted(
        rows,
        key=lambda row: (
            due_date_of(row) or date.max,
            str(row.get("slug") or ""),
        ),
    )
    groups: "OrderedDict[str, dict[str, Any]]" = OrderedDict()
    for row in ordered:
        key = month_key(row)
        group = groups.setdefault(
            key,
            {
                "key": key,
                "label": month_label(key),
                "now": key == now.strftime("%Y-%m"),
                "tiles": [],
                "amounts": 0,
                "total": 0,
            },
        )
        tile = tile_view(row, now)
        group["tiles"].append(tile)
        if tile["amount"] not in (None, ""):
            group["amounts"] += 1
            group["total"] += int(tile["amount"] or 0)
    months: list[dict[str, Any]] = []
    for group in groups.values():
        count = len(group["tiles"])
        has_report = any(tile["kind"] == "report" for tile in group["tiles"])
        noun = "item" if has_report else "grant"
        months.append(
            {
                "key": group["key"],
                "label": group["label"],
                "now": group["now"],
                "count": count,
                "count_label": f"{count} {noun}{'' if count == 1 else 's'}",
                "total": group["total"],
                "total_label": (
                    money(group["total"]) if group["amounts"] else "no amount recorded"
                ),
                "tiles": group["tiles"],
            }
        )
    return months


def filter_rows(
    rows: Iterable[Mapping[str, Any]], name: str = "all", now: Optional[date] = None
) -> list[dict[str, Any]]:
    """Apply the segmented filter above the months."""
    now = now or today()
    source = list(rows)
    wanted = name if name in {key for key, _ in FILTERS} else "all"
    if wanted == "applications":
        return [row for row in source if str(row.get("kind")) != "report"]
    if wanted == "reports":
        return [row for row in source if str(row.get("kind")) == "report"]
    if wanted == "due":
        return [
            row
            for row in source
            if month_key(row) == now.strftime("%Y-%m")
            and str(row.get("status") or "") not in FINISHED_STATUSES
        ]
    return source


def filter_options(
    rows: Iterable[Mapping[str, Any]], current: str, now: Optional[date] = None
) -> list[dict[str, Any]]:
    """The four segments with their counts, one marked ``on``."""
    now = now or today()
    source = list(rows)
    options = []
    for key, label in FILTERS:
        count = len(filter_rows(source, key, now))
        options.append(
            {
                "key": key,
                "label": label,
                "count": count,
                "on": key == current,
                "href": f"/money/grants?filter={key}" if key != "all" else "/money/grants",
            }
        )
    return options


def reports_due_months(rows: Iterable[Mapping[str, Any]]) -> str:
    """``Feb and Jun`` for the reports still owed, or a sentence when none."""
    months: list[str] = []
    for row in rows:
        if str(row.get("kind")) != "report":
            continue
        if str(row.get("status") or "") == "reported":
            continue
        due = due_date_of(row)
        label = due.strftime("%b") if due else ""
        if label and label not in months:
            months.append(label)
    if not months:
        return "no reporting obligations"
    if len(months) == 1:
        return f"due {months[0]}"
    return f"due {' and '.join(months)}"


def summarize(
    rows: Iterable[Mapping[str, Any]], now: Optional[date] = None
) -> dict[str, Any]:
    """The four stat cards' numbers and their honest detail lines."""
    now = now or today()
    source = list(rows)
    open_rows = [
        row
        for row in source
        if str(row.get("kind")) != "report"
        and str(row.get("status") or "") not in FINISHED_STATUSES
    ]
    open_total = sum(int(row.get("amount") or 0) for row in open_rows)
    reports_owed = [
        row
        for row in source
        if str(row.get("kind")) == "report"
        and str(row.get("status") or "") != "reported"
    ]
    due = [
        row
        for row in source
        if month_key(row) == now.strftime("%Y-%m")
        and str(row.get("status") or "") not in FINISHED_STATUSES
    ]
    drafted = [
        row for row in source if str(row.get("status") or "") == "draft"
    ]
    overdue = [
        row for row in source if grants_repo.is_overdue(row, now)
    ]
    open_detail = (
        f"{money(open_total)} asked in total" if open_total else "no amounts recorded yet"
    )
    if overdue:
        open_detail += f" · {_plural(len(overdue), 'overdue')}"
    return {
        "open": len(open_rows),
        "open_detail": open_detail,
        "due": len(due),
        "due_detail": f"in {now.strftime('%B')}" if due else f"nothing due in {now.strftime('%B')}",
        "drafted": len(drafted),
        "drafted_detail": "waiting on you to finish" if drafted else "nothing half-drafted",
        "reports": len(reports_owed),
        "reports_detail": reports_due_months(reports_owed),
        "overdue": len(overdue),
    }


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------


def run_state(run: Optional[Mapping[str, Any]]) -> str:
    """The fine-grained state stored under ``params.state``."""
    if not run:
        return ""
    params = run.get("params") or {}
    state = str(params.get("state") or "")
    if state:
        return state
    return {
        "running": "running",
        "ok": "ready",
        "partial": "needs_human",
        "failed": "failed",
    }.get(str(run.get("status") or ""), "")


def run_hint(run: Optional[Mapping[str, Any]]) -> str:
    """The one-line hint above the run log."""
    if not run:
        return "no run yet"
    params = run.get("params") or {}
    run_id = str(run.get("_id") or "")
    started = run.get("started_at")
    bits = [f"run #{run_id[-6:]}" if run_id else "run"]
    if params.get("grant_funder"):
        bits.append(str(params["grant_funder"]))
    if isinstance(started, datetime):
        moment = started if started.tzinfo else started.replace(tzinfo=timezone.utc)
        bits.append(f"started {moment.astimezone().strftime('%H:%M:%S')}")
    return " · ".join(bits)


def run_view(run: Mapping[str, Any]) -> dict[str, Any]:
    """The JSON the run log polls; the same shape the listings run log uses."""
    params = run.get("params") or {}
    steps = [
        step_view(step) for step in params.get("steps") or [] if isinstance(step, dict)
    ]
    failed = next((step for step in reversed(steps) if step["state"] == "failed"), None)
    return {
        "run_id": str(run.get("_id") or params.get("run_id") or ""),
        "slug": str(params.get("slug") or ""),
        "status": run_state(run),
        "steps": steps,
        "screenshot": str(params.get("screenshot") or ""),
        "started_at": iso(run.get("started_at")),
        "finished_at": iso(run.get("finished_at")),
        "error": failed["message"] if failed else "",
        "actions": [],
        "hint": run_hint(run),
    }


def history_items(runs: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The grant page's history lines, newest first."""
    items: list[dict[str, Any]] = []
    for run in runs:
        params = run.get("params") or {}
        state = run_state(run)
        steps = [step for step in params.get("steps") or [] if isinstance(step, dict)]
        last = steps[-1] if steps else {}
        started = run.get("started_at")
        if isinstance(started, datetime):
            moment = started if started.tzinfo else started.replace(tzinfo=timezone.utc)
            when = moment.astimezone().strftime("%d %b %Y %H:%M")
        else:
            when = ""
        items.append(
            {
                "run_id": str(run.get("_id") or ""),
                "when": when,
                "label": {
                    "ready": "Filled in Chrome",
                    "failed": "Fill failed",
                    "needs_human": "Stopped for a person",
                    "queued": "Queued",
                    "running": "Running",
                }.get(state, state or "Run"),
                "detail": str(last.get("message") or ""),
                "tone": RUN_TONES.get(state, ""),
                "screenshot": str(params.get("screenshot") or ""),
            }
        )
    return items


# ---------------------------------------------------------------------------
# The document library
# ---------------------------------------------------------------------------


def scan_documents(directory: Optional[Path] = None) -> list[dict[str, str]]:
    """Every file under ``Fundraising/grants/`` as ``{name, path}``."""
    folder = directory or GRANTS_DOC_DIR
    try:
        entries = sorted(folder.iterdir())
    except (FileNotFoundError, NotADirectoryError, PermissionError):
        return []
    documents: list[dict[str, str]] = []
    for path in entries:
        if not path.is_file():
            continue
        try:
            relative = path.relative_to(DOCUMENT_ROOT).as_posix()
        except ValueError:
            relative = path.as_posix()
        documents.append({"name": path.name, "path": relative})
    return documents


def normalize_documents(value: Any) -> list[dict[str, str]]:
    """Accept dicts or paths and keep only ``{name, path}`` pairs."""
    documents: list[dict[str, str]] = []
    seen: set[str] = set()
    for entry in value or ():
        if isinstance(entry, Mapping):
            raw = str(entry.get("path") or "").strip()
            name = str(entry.get("name") or "").strip() or Path(raw).name
        elif isinstance(entry, str):
            raw = entry.strip()
            name = Path(raw).name
        else:
            continue
        if not raw or raw in seen:
            continue
        seen.add(raw)
        documents.append({"name": name, "path": raw})
    return documents


def profile_view(stored: Optional[Mapping[str, Any]] = None) -> dict[str, Any]:
    """A stored ``settings.grant_profile`` merged over the empty defaults."""
    merged = dict(DEFAULT_PROFILE)
    merged.update({key: value for key, value in (stored or {}).items() if key in merged})
    for key in PROFILE_TEXT_FIELDS:
        merged[key] = str(merged.get(key) or "")
    merged["documents"] = normalize_documents(merged.get("documents"))
    return merged


# ---------------------------------------------------------------------------
# Mongo-backed store
# ---------------------------------------------------------------------------


class GrantsStore:
    """The grants screen's read/write path over the committed repositories."""

    def rows(self) -> list[dict[str, Any]]:
        return grants_repo.list_grants()

    def get(self, slug: str) -> Optional[dict[str, Any]]:
        return grants_repo.get_grant(slug)

    def create(self, doc: Mapping[str, Any]) -> dict[str, Any]:
        return grants_repo.create_grant(doc)

    def update_field(self, slug: str, field: str, value: Any) -> dict[str, Any]:
        return grants_repo.update_field(slug, field, value)

    def set_status(self, slug: str, status: str) -> dict[str, Any]:
        return grants_repo.set_status(slug, status)

    # -- profile ----------------------------------------------------------

    def profile(self) -> dict[str, Any]:
        return profile_view(settings_repo.get_setting(PROFILE_KEY, {}))

    def save_profile(self, profile: Mapping[str, Any]) -> dict[str, Any]:
        clean = profile_view(profile)
        settings_repo.set_setting(PROFILE_KEY, clean)
        return clean

    def documents(self) -> list[dict[str, str]]:
        return scan_documents()

    def ledger(self) -> dict[str, int]:
        return fill_lib.ledger()

    # -- runs -------------------------------------------------------------

    def begin_run(self, grant: Mapping[str, Any]) -> str:
        """Insert the audit row and put the grant in ``filling``."""
        slug = str(grant.get("slug") or "")
        params = {
            "slug": slug,
            "grant_funder": str(grant.get("funder") or ""),
            "grant_kind": str(grant.get("kind") or ""),
            "from_status": str(grant.get("status") or "draft"),
            "state": "queued",
            "steps": [],
            "screenshot": "",
            "by": "console",
        }
        run_id = runs_repo.start_run("form_fill", params)
        grants_repo.set_status(slug, "filling")
        return str(run_id)

    def append_step(self, run_id: str, step: Any) -> bool:
        return runs_repo.append_step(
            run_id,
            {
                "state": step.state,
                "message": step.message,
                "at": step.at,
                "screenshot": step.screenshot,
            },
        )

    def finish_run(self, run_id: str, state: str, screenshot: str, steps: int) -> bool:
        run = self.run(run_id)
        params = (run or {}).get("params") or {}
        runs_repo.set_params(run_id, {"state": state, "screenshot": screenshot})
        finished = runs_repo.finish_run(
            run_id,
            {"ready": "ok", "needs_human": "partial"}.get(state, "failed"),
            counts={"steps": steps, "screenshots": 1 if screenshot else 0},
        )
        slug = str(params.get("slug") or "")
        if slug:
            try:
                if state == "ready":
                    grants_repo.set_status(slug, "ready")
                else:
                    grants_repo.set_status(
                        slug, str(params.get("from_status") or "draft")
                    )
            except grants_repo.GrantError:
                pass
        return finished

    def run(self, run_id: str) -> Optional[dict[str, Any]]:
        doc = runs_repo.get_run(run_id)
        if doc is None or doc.get("kind") != "form_fill":
            return None
        return doc

    def history(self, slug: str, limit: int = 10) -> list[dict[str, Any]]:
        return runs_repo.list_for_slug("form_fill", slug, limit=limit)

    def latest_run(self, slug: str) -> Optional[dict[str, Any]]:
        runs = runs_repo.list_for_slug("form_fill", slug, limit=1)
        return runs[0] if runs else None

    def active_run(self, slug: str) -> Optional[dict[str, Any]]:
        run = self.latest_run(slug)
        return run if run is not None and run_state(run) in ("queued", "running") else None


def get_grant_store() -> GrantsStore:
    """FastAPI dependency; the route tests override this with a fake."""
    return GrantsStore()
