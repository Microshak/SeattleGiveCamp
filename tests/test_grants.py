"""PRD 50 · the grant calendar, the profile and the fill that stops short.

Offline throughout: the store is an in-memory fake, the browser is a recording
fake session and the fill driver is replaced with a scripted one.  No test
starts Chrome, Playwright, a network request or a Mongo connection, so the
suite passes with no database and no browser.

The one clock in this file (``TEST_TODAY``) is a *test clock*, not an event
fact: rows are placed around it so "current month", "7 days left" and "overdue"
are checkable.  The two real dates the PRD names (TEEEM's reports) are asserted
in the seed test.
"""

from __future__ import annotations

import copy
import re
import threading
import time
from datetime import date, datetime, time as clock, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping, Optional

import pytest
from fastapi.testclient import TestClient

from app import grant_runs, grant_stores
from app.grant_stores import DEFAULT_PROFILE, get_grant_store
from app.main import create_app
from sgc import browser as browser_lib
from sgc import cli
from sgc.channels.base import Step
from sgc.facts import load_facts
from sgc.grants import fill as fill_lib
from sgc.grants import seed as seed_lib
from sgc.repo import grants as grants_repo
from sgc.repo.grants import GrantError
from sgc.schema import COLLECTIONS

REPO_ROOT = Path(__file__).resolve().parents[1]
FACTS_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "facts.yaml"

#: The test's fixed clock (not an event fact).
TEST_TODAY = date(2026, 12, 8)


# ---------------------------------------------------------------------------
# Rows and the offline store
# ---------------------------------------------------------------------------


def make_row(
    slug: str,
    funder: str,
    *,
    kind: str = "application",
    due: Optional[date] = None,
    status: str = "draft",
    amount: Optional[int] = None,
    url: str = "",
    purpose: str = "",
    fields: tuple[str, ...] = (),
    docs: tuple[str, ...] = (),
) -> dict[str, Any]:
    day = due or TEST_TODAY
    moment = datetime.combine(day, clock.min, tzinfo=timezone.utc)
    return {
        "slug": slug,
        "funder": funder,
        "purpose": purpose or f"{funder} purpose",
        "kind": kind,
        "amount": amount,
        "due_date": moment,
        "status": status,
        "url": url or None,
        "required_fields": list(fields),
        "required_docs": list(docs),
        "application": {
            "sent_at": None,
            "submitted_at": None,
            "decision": "",
            "awarded_amount": None,
        },
        "report": {
            "period": "",
            "due_date": moment if kind == "report" else None,
            "submitted_at": None,
        },
        "notes": "",
    }


def grant_rows() -> list[dict[str, Any]]:
    """Five rows around the test clock: this month, next month, February, late."""
    return [
        make_row(
            "becu",
            "BECU Foundation",
            due=date(TEST_TODAY.year, TEST_TODAY.month, 15),
            amount=10000,
            url="https://example.test/becu",
            purpose="Community tech grant",
            fields=("Legal name", "EIN", "Project narrative"),
            docs=("501(c)(3) letter",),
        ),
        make_row(
            "medina",
            "Medina Foundation",
            due=date(TEST_TODAY.year, TEST_TODAY.month, 31),
            amount=5000,
            purpose="General operating",
            fields=("Legal name", "Budget"),
        ),
        make_row(
            "murdock",
            "M.J. Murdock Charitable Trust",
            due=date(TEST_TODAY.year + 1, 1, 15),
            amount=25000,
            status="ready",
            url="https://example.test/murdock",
        ),
        make_row(
            "teeem-progress-report",
            "TEEEM",
            kind="report",
            due=date(2027, 2, 28),
            status="report_due",
            purpose="Progress report",
        ),
        make_row(
            "stale",
            "Old Funder",
            due=date(TEST_TODAY.year, TEST_TODAY.month, 1),
            amount=1000,
            url="https://example.test/stale",
            status="draft",
        ),
    ]


class FakeGrantStore:
    """The same method surface as ``app.grant_stores.GrantsStore``, in memory."""

    def __init__(
        self,
        rows: Optional[list[dict[str, Any]]] = None,
        *,
        profile: Optional[dict[str, Any]] = None,
        documents: Optional[list[dict[str, str]]] = None,
        ledger: Optional[dict[str, int]] = None,
    ) -> None:
        self.row_docs = [copy.deepcopy(row) for row in (rows if rows is not None else grant_rows())]
        self.runs: dict[str, dict[str, Any]] = {}
        self.run_order: list[str] = []
        self._sequence = 0
        self._lock = threading.RLock()
        self.profile_doc = copy.deepcopy(profile or dict(DEFAULT_PROFILE))
        self.document_docs = list(documents or [])
        self.ledger_doc = dict(
            ledger
            or {
                "organizations_reached": 6417,
                "volunteers": 128,
                "campaigns_run": 11,
            }
        )

    # -- helpers ----------------------------------------------------------

    def _next_run_id(self) -> str:
        self._sequence += 1
        return f"run{self._sequence:04d}"

    def _row(self, slug: str) -> Optional[dict[str, Any]]:
        for row in self.row_docs:
            if row.get("slug") == slug:
                return row
        return None

    # -- reads ------------------------------------------------------------

    def rows(self) -> list[dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self.row_docs)

    def get(self, slug: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._row(slug)
            return copy.deepcopy(row) if row else None

    def profile(self) -> dict[str, Any]:
        return grant_stores.profile_view(self.profile_doc)

    def documents(self) -> list[dict[str, str]]:
        return [dict(doc) for doc in self.document_docs]

    def ledger(self) -> dict[str, int]:
        return dict(self.ledger_doc)

    def history(self, slug: str, limit: int = 10) -> list[dict[str, Any]]:
        with self._lock:
            found = [
                copy.deepcopy(run)
                for run in self.runs.values()
                if str((run.get("params") or {}).get("slug") or "") == slug
            ]
        found.sort(key=lambda run: run["started_at"], reverse=True)
        return found[:limit]

    def latest_run(self, slug: str) -> Optional[dict[str, Any]]:
        found = self.history(slug, limit=1)
        return found[0] if found else None

    def active_run(self, slug: str) -> Optional[dict[str, Any]]:
        run = self.latest_run(slug)
        if run is not None and grant_stores.run_state(run) in ("queued", "running"):
            return run
        return None

    def run(self, run_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            run = self.runs.get(run_id)
            return copy.deepcopy(run) if run else None

    # -- writes -----------------------------------------------------------

    def create(self, doc: Mapping[str, Any]) -> dict[str, Any]:
        row = grants_repo._document(doc)
        with self._lock:
            if self._row(str(row["slug"])):
                raise GrantError(
                    "duplicate_slug", f"A grant with the slug {row['slug']!r} already exists."
                )
            self.row_docs.append(row)
            return copy.deepcopy(row)

    def update_field(self, slug: str, field: str, value: Any) -> dict[str, Any]:
        with self._lock:
            row = self._row(slug)
            if row is None:
                raise GrantError("not_found", f"No grant has the slug {slug!r}.")
            if field not in grants_repo.EDITABLE_FIELDS:
                raise GrantError("invalid_field", f"{field!r} is not editable")
            row[field] = grants_repo._coerce_field(field, value)
            if field == "due_date" and row.get("kind") == "report":
                row["report"]["due_date"] = row["due_date"]
            return copy.deepcopy(row)

    def set_status(self, slug: str, status: str) -> dict[str, Any]:
        with self._lock:
            row = self._row(slug)
            if row is None:
                raise GrantError("not_found", f"No grant has the slug {slug!r}.")
            if status not in grants_repo.TRANSITIONS:
                raise GrantError("invalid_status", f"Unknown grant status {status!r}")
            if not grants_repo.can_transition(str(row.get("status") or "draft"), status):
                raise GrantError(
                    "invalid_transition",
                    f"A grant cannot go from {row['status']!r} to {status!r}.",
                )
            row["status"] = status
            return copy.deepcopy(row)

    def save_profile(self, profile: Mapping[str, Any]) -> dict[str, Any]:
        self.profile_doc = grant_stores.profile_view(profile)
        return copy.deepcopy(self.profile_doc)

    # -- runs -------------------------------------------------------------

    def begin_run(self, grant: Mapping[str, Any]) -> str:
        with self._lock:
            row = self._row(str(grant.get("slug") or ""))
            if row is None:
                raise GrantError("not_found", "No such grant")
            run_id = self._next_run_id()
            now = datetime.now(timezone.utc)
            self.runs[run_id] = {
                "_id": run_id,
                "kind": "form_fill",
                "status": "running",
                "started_at": now,
                "finished_at": None,
                "params": {
                    "slug": row["slug"],
                    "grant_funder": row["funder"],
                    "from_status": row["status"],
                    "state": "queued",
                    "steps": [],
                    "screenshot": "",
                },
            }
            self.run_order.append(run_id)
            row["status"] = "filling"
            return run_id

    def append_step(self, run_id: str, step: Step) -> bool:
        with self._lock:
            run = self.runs[run_id]
            run["params"]["steps"].append(
                {
                    "state": step.state,
                    "message": step.message,
                    "at": step.at,
                    "screenshot": step.screenshot,
                }
            )
            run["params"]["state"] = step.state
            return True

    def finish_run(self, run_id: str, state: str, screenshot: str, steps: int) -> bool:
        with self._lock:
            run = self.runs[run_id]
            run["params"]["state"] = state
            run["params"]["screenshot"] = screenshot
            run["status"] = {"ready": "ok", "needs_human": "partial"}.get(state, "failed")
            run["finished_at"] = datetime.now(timezone.utc)
            run["counts"] = {"steps": steps}
            row = self._row(str(run["params"].get("slug") or ""))
            if row is not None:
                row["status"] = (
                    "ready" if state == "ready" else str(run["params"].get("from_status"))
                )
            return True


class FakeDriver:
    """A driver that yields a script and never touches a browser."""

    def __init__(self, steps: list[Step], gate: Optional[threading.Event] = None) -> None:
        self.steps = steps
        self.gate = gate

    def run(
        self,
        session: Any,
        grant: Mapping[str, Any],
        answers: Mapping[str, str],
        documents: Any = None,
    ) -> Iterator[Step]:
        for step in self.steps:
            if self.gate is not None:
                self.gate.wait(timeout=5)
            yield Step(step.state, step.message, screenshot=step.screenshot)


class FakeSession:
    """Records every browser call; the only write is a screenshot."""

    def __init__(self, *, selectors: Optional[set[str]] = None) -> None:
        self.selectors = selectors or set()
        self.calls: list[tuple[Any, ...]] = []
        self.closed = False

    def goto(self, url: str) -> None:
        self.calls.append(("goto", url))

    def exists(self, selector: str) -> bool:
        self.calls.append(("exists", selector))
        return selector in self.selectors

    def fill(self, selector: str, text: str) -> None:
        self.calls.append(("fill", selector, text))

    def set_input_files(self, selector: str, paths: list[str]) -> None:
        self.calls.append(("attach", selector, list(paths)))

    def stop_before_submit(self, name: str = "grant") -> str:
        self.calls.append(("screenshot", name))
        return f"/tmp/{name}.png"

    def close(self) -> None:
        self.closed = True


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def clear_active_runs():
    """A failed test must not leave a grant reserved for the next one."""
    grant_runs._ACTIVE.clear()
    yield
    grant_runs._ACTIVE.clear()


@pytest.fixture()
def store() -> FakeGrantStore:
    return FakeGrantStore()


@pytest.fixture()
def client(monkeypatch, store):
    monkeypatch.setenv("SGC_ENV", "test")
    monkeypatch.setenv("SGC_FACTS_PATH", str(FACTS_FIXTURE))
    monkeypatch.setattr(grant_stores, "today", lambda: TEST_TODAY)
    application = create_app()
    application.dependency_overrides[get_grant_store] = lambda: store
    with TestClient(application) as test_client:
        yield test_client


def wait_for(predicate, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def run_state(store: FakeGrantStore, run_id: str) -> str:
    return grant_stores.run_state(store.runs.get(run_id))


def tile_chunk(body: str, slug: str) -> str:
    """The rendered tile for one slug (used to scope assertions)."""
    marker = body.index(f'data-grant="{slug}"')
    start = body.rfind('<div class="ltile', 0, marker)
    end = body.find('<div class="ltile', marker)
    return body[start : end if end != -1 else len(body)]


def month_chunk(body: str, label: str) -> str:
    """The rendered group for one month, header included."""
    start = body.index(f"<h2>{label}</h2>")
    start = body.rfind('<div class="mgroup">', 0, start)
    end = body.find('<div class="mgroup">', start + 1)
    return body[start : end if end != -1 else len(body)]


# ---------------------------------------------------------------------------
# Grouping, the current month and the 7-day amber
# ---------------------------------------------------------------------------


def test_tiles_are_grouped_by_month_in_order_with_counts_and_sums(client):
    body = client.get("/money/grants").text
    labels = re.findall(r'<div class="mgh[^"]*">\s*<h2>([^<]+)</h2>', body)
    assert labels == ["December 2026", "January 2027", "February 2027"]
    december = month_chunk(body, "December 2026")
    assert "3 grants" in december
    assert "$16,000" in december
    assert 'data-grant="becu"' in december
    assert 'data-grant="stale"' in december
    january = month_chunk(body, "January 2027")
    assert "1 grant" in january
    assert "$25,000" in january
    february = month_chunk(body, "February 2027")
    assert "1 item" in february
    assert "no amount recorded" in february


def test_current_month_is_marked_and_seven_days_shows_amber_days_left(client):
    body = client.get("/money/grants").text
    assert '<div class="mgh now">' in body
    assert '<div class="mgh now">' in month_chunk(body, "December 2026")
    becu = tile_chunk(body, "becu")
    assert 'class="due hot"' in becu
    assert "15 Dec · 7 days left" in becu
    # Well beyond a week is not highlighted.
    january = tile_chunk(body, "murdock")
    assert 'class="due"' in january
    assert "15 Jan" in january


def test_a_report_renders_with_report_due_and_opens_the_report(client):
    body = client.get("/money/grants").text
    report = tile_chunk(body, "teeem-progress-report")
    assert 'data-status="report_due"' in report
    assert "report due" in report
    assert "st-amber" in report
    assert "Open report" in report
    assert "Fill form" not in report
    assert '<a class="btn sm" href="/money/grants/teeem-progress-report">Open report</a>' in report


def test_a_grant_with_no_url_shows_a_disabled_fill_form_and_the_reason(client):
    body = client.get("/money/grants").text
    medina = tile_chunk(body, "medina")
    assert "Fill form" in medina
    assert "disabled" in medina
    assert "no form URL recorded" in medina
    assert '<form method="post"' not in medina
    becu = tile_chunk(body, "becu")
    assert 'data-run-form' in becu
    assert 'action="/money/grants/becu/fill"' in becu


def test_overdue_is_counted_in_the_stat_row_and_styled_distinctly(client):
    body = client.get("/money/grants").text
    stats = body.split('<div class="grid g4"', 1)[1].split('class="note info"', 1)[0]
    assert "1 overdue" in stats
    assert 'class="stat bad"' in stats
    stale = tile_chunk(body, "stale")
    assert 'class="ltile overdue"' in stale
    assert "overdue" in stale
    assert "7 days overdue" in stale
    assert 'class="due over"' in stale


def test_the_stat_row_counts_applications_separately_from_reports(client):
    body = client.get("/money/grants").text
    stats = body.split('<div class="grid g4"', 1)[1].split('class="note info"', 1)[0]
    # Four applications are open (BECU, Medina, Murdock, the overdue one); one
    # report is owed, and it is not counted as an application.
    assert re.search(
        r'<div class="k">Open applications</div>\s*<div class="v">4</div>', stats
    )
    assert re.search(r'<div class="k">Reports owed</div>\s*<div class="v">1</div>', stats)
    # December holds three unfinished rows: BECU, Medina and the late one.
    assert re.search(r'<div class="k">Due this month</div>\s*<div class="v">3</div>', stats)


# ---------------------------------------------------------------------------
# Editing: a due-date change moves the tile
# ---------------------------------------------------------------------------


def test_changing_a_due_date_moves_the_tile_to_the_other_month(client, store):
    response = client.post(
        "/money/grants/becu/field",
        data={"field": "due_date", "value": "2027-03-05", "next": "/money/grants"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/money/grants"
    body = client.get("/money/grants").text
    december = month_chunk(body, "December 2026")
    march = month_chunk(body, "March 2027")
    assert 'data-grant="becu"' not in december
    assert 'data-grant="becu"' in march
    assert "5 Mar" in march
    assert str(store.get("becu")["due_date"]).startswith("2027-03-05")


def test_an_uneditable_field_is_refused(client):
    response = client.post(
        "/money/grants/becu/field",
        data={"field": "applications", "value": "x"},
        follow_redirects=False,
    )
    assert response.status_code == 400
    assert "nothing was saved" in response.text.lower()


# ---------------------------------------------------------------------------
# Status transitions
# ---------------------------------------------------------------------------


def test_status_transitions_accept_the_next_step_and_refuse_skipping(client, store):
    response = client.post(
        "/money/grants/becu/status", data={"status": "submitted"}, follow_redirects=False
    )
    assert response.status_code == 303
    assert store.get("becu")["status"] == "submitted"

    awarded = client.post(
        "/money/grants/becu/status", data={"status": "awarded"}, follow_redirects=False
    )
    assert awarded.status_code == 303
    assert store.get("becu")["status"] == "awarded"

    refused = client.post(
        "/money/grants/becu/status", data={"status": "declined"}, follow_redirects=False
    )
    assert refused.status_code == 400
    assert "cannot go from" in refused.text
    assert store.get("becu")["status"] == "awarded"


def test_an_unknown_status_is_refused(client):
    response = client.post(
        "/money/grants/becu/status", data={"status": "nonsense"}, follow_redirects=False
    )
    assert response.status_code == 400
    assert "Unknown grant status" in response.text


# ---------------------------------------------------------------------------
# The seed: exactly TEEEM's two reports, inserted only once
# ---------------------------------------------------------------------------


class SeedRepo:
    """The ``grants_repo`` seam the seed module talks to, in memory."""

    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}

    def exists(self, slug: str) -> bool:
        return slug in self.rows

    def create_grant(self, row: Mapping[str, Any]) -> dict[str, Any]:
        self.rows[str(row["slug"])] = dict(row)
        return dict(row)


def test_cli_grants_seed_inserts_only_the_two_teeem_reports(monkeypatch, capsys):
    repo = SeedRepo()
    monkeypatch.setattr(seed_lib, "grants_repo", repo)

    assert cli.main(["grants", "seed"]) == 0
    first = capsys.readouterr().out
    assert "inserted 2 grant(s); 0 already present" in first
    assert len(seed_lib.TEEEM_REPORTS) == 2
    assert len(repo.rows) == 2
    due = {
        grants_repo.as_date(row["due_date"]) for row in repo.rows.values()
    }
    assert due == {date(2027, 2, 28), date(2027, 6, 30)}
    assert {row["kind"] for row in repo.rows.values()} == {"report"}
    assert {row["funder"] for row in repo.rows.values()} == {"TEEEM"}

    assert cli.main(["grants", "seed"]) == 0
    second = capsys.readouterr().out
    assert "inserted 0 grant(s); 2 already present" in second
    assert len(repo.rows) == 2


# ---------------------------------------------------------------------------
# The fill job
# ---------------------------------------------------------------------------


def test_fill_runs_a_fake_driver_and_stops_before_submit(client, store, monkeypatch):
    driver = FakeDriver(
        [
            Step("running", "opened the funder's form"),
            Step(
                "ready",
                "stopped before submit",
                screenshot="/tmp/becu-filled.png",
            ),
        ]
    )
    monkeypatch.setattr(fill_lib, "DEFAULT_DRIVER", driver)
    monkeypatch.setattr(browser_lib, "connect", lambda *args, **kwargs: FakeSession())

    response = client.post("/money/grants/becu/fill", headers={"accept": "application/json"})
    assert response.status_code == 202, response.text
    payload = response.json()
    assert payload["status"] == "queued"
    assert payload["slug"] == "becu"
    run_id = payload["run_id"]
    assert wait_for(lambda: run_state(store, run_id) == "ready")
    assert store.get("becu")["status"] == "ready"

    detail = client.get(f"/money/grants/becu/fill/{run_id}").json()
    assert detail["status"] == "ready"
    assert [step["state"] for step in detail["steps"]] == ["running", "running", "ready"]
    assert detail["steps"][-1]["message"] == "stopped before submit"
    assert detail["screenshot"] == "/tmp/becu-filled.png"
    assert detail["actions"] == []
    assert [step["time"] for step in detail["steps"]] == sorted(
        step["time"] for step in detail["steps"]
    )

    body = client.get("/money/grants/becu").text
    assert "stopped before submit" in body
    assert "/tmp/becu-filled.png" in body
    assert "ready to submit" in body

    wrong_grant = client.get(f"/money/grants/medina/fill/{run_id}")
    assert wrong_grant.status_code == 404


def test_a_report_never_starts_a_fill(client, store):
    response = client.post(
        "/money/grants/teeem-progress-report/fill",
        headers={"accept": "application/json"},
    )
    assert response.status_code == 400
    assert "reporting obligation" in response.json()["error"]
    assert store.runs == {}


def test_a_grant_without_a_url_never_starts_a_fill(client, store):
    response = client.post("/money/grants/medina/fill", headers={"accept": "application/json"})
    assert response.status_code == 400
    assert "no form URL recorded" in response.json()["error"]
    assert store.runs == {}


def test_a_second_fill_while_running_is_a_409(client, store, monkeypatch):
    gate = threading.Event()
    monkeypatch.setattr(
        fill_lib,
        "DEFAULT_DRIVER",
        FakeDriver([Step("ready", "stopped before submit")], gate=gate),
    )
    monkeypatch.setattr(browser_lib, "connect", lambda *args, **kwargs: FakeSession())
    first = client.post("/money/grants/becu/fill", headers={"accept": "application/json"})
    assert first.status_code == 202
    second = client.post("/money/grants/becu/fill", headers={"accept": "application/json"})
    assert second.status_code == 409
    gate.set()
    assert wait_for(lambda: run_state(store, first.json()["run_id"]) == "ready")


def test_chrome_missing_is_a_readable_failed_run(client, store, monkeypatch):
    def not_running(*args, **kwargs):
        raise browser_lib.BrowserUnavailable(
            browser_lib.unavailable_message("http://127.0.0.1:9222")
        )

    monkeypatch.setattr(
        fill_lib,
        "DEFAULT_DRIVER",
        FakeDriver([Step("ready", "stopped before submit")]),
    )
    monkeypatch.setattr(browser_lib, "connect", not_running)
    response = client.post("/money/grants/becu/fill", headers={"accept": "application/json"})
    assert response.status_code == 202
    run_id = response.json()["run_id"]
    assert wait_for(lambda: run_state(store, run_id) == "failed")
    detail = client.get(f"/money/grants/becu/fill/{run_id}").json()
    assert "Chrome isn't running on :9222 — start it with" in detail["error"]
    assert store.get("becu")["status"] == "draft"


def test_a_form_post_without_javascript_redirects_to_the_run_log(client, store, monkeypatch):
    gate = threading.Event()
    monkeypatch.setattr(
        fill_lib,
        "DEFAULT_DRIVER",
        FakeDriver([Step("ready", "stopped before submit")], gate=gate),
    )
    monkeypatch.setattr(browser_lib, "connect", lambda *args, **kwargs: FakeSession())
    response = client.post(
        "/money/grants/becu/fill", headers={"accept": "text/html"}, follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"].startswith("/money/grants/becu?run=")
    gate.set()
    assert wait_for(lambda: grant_runs.active_slugs() == set())


# ---------------------------------------------------------------------------
# The driver and the answers
# ---------------------------------------------------------------------------


def test_answers_join_facts_profile_and_ledger():
    facts = load_facts(FACTS_FIXTURE)
    profile = {
        "mission": "We build software for nonprofits.",
        "narrative": "One weekend, many teams.",
        "budget": "",
        "outcomes": "",
        "documents": [],
    }
    answers = fill_lib.answers_from(
        profile, facts, {"organizations_reached": 6417, "volunteers": 128, "campaigns_run": 11}
    )
    assert answers["legal_name"] == "Test GiveCamp"
    assert answers["ein"] == "00-0000000"
    assert answers["status"] == "501(c)(3)"
    assert answers["founded"] == "2001"
    assert answers["contact_email"] == "facts@example.test"
    assert answers["mission"] == "We build software for nonprofits."
    assert answers["narrative"] == "One weekend, many teams."
    assert answers["organizations_reached"] == "6,417"
    assert answers["volunteers"] == "128"
    assert answers["campaigns_run"] == "11"
    # The fixture's address has no street or city, so it is omitted, never guessed.
    assert "address" not in answers
    assert "" not in answers.values()


def test_driver_types_the_answers_screenshots_and_never_clicks():
    session = FakeSession(
        selectors={
            "input[name*=legal i]",
            "input[name*=ein i]",
            "textarea[name*=mission i]",
        }
    )
    grant = make_row("becu", "BECU Foundation", url="https://example.test/form")
    answers = {
        "legal_name": "Test GiveCamp",
        "ein": "00-0000000",
        "mission": "We build software.",
        "volunteers": "128",
    }
    steps = list(
        fill_lib.run_fill(fill_lib.GrantFormDriver(), session, grant, answers, [])
    )
    assert steps[0].state == "running"
    assert steps[-1].state == "ready"
    assert "stopped before submit" in steps[-1].message
    assert steps[-1].screenshot.endswith("-becu.png")
    fills = [call for call in session.calls if call[0] == "fill"]
    assert ("fill", "input[name*=legal i]", "Test GiveCamp") in fills
    assert ("fill", "input[name*=ein i]", "00-0000000") in fills
    assert ("goto", "https://example.test/form") in session.calls
    assert session.calls[-1][0] == "screenshot"
    assert not [call for call in session.calls if call[0] == "click"]


def test_driver_attaches_documents_that_exist(tmp_path):
    document = tmp_path / "letter.pdf"
    document.write_bytes(b"%PDF-1.4 test")
    session = FakeSession(
        selectors={"input[type=file]", "input[name*=legal i]"}
    )
    grant = make_row("becu", "BECU Foundation", url="https://example.test/form")
    steps = list(
        fill_lib.run_fill(
            fill_lib.GrantFormDriver(),
            session,
            grant,
            {"legal_name": "Test GiveCamp"},
            [{"name": "letter.pdf", "path": str(document)}],
        )
    )
    attachments = [call for call in session.calls if call[0] == "attach"]
    assert attachments == [("attach", "input[type=file]", [str(document)])]
    assert any("attached 1 document" in step.message for step in steps)
    assert steps[-1].message.endswith(
        "correct anything it disagrees with, and press submit yourself."
    )


def test_driver_without_a_url_asks_a_person_instead_of_driving():
    session = FakeSession()
    steps = list(
        fill_lib.run_fill(
            fill_lib.GrantFormDriver(),
            session,
            make_row("medina", "Medina Foundation"),
            {"legal_name": "Test GiveCamp"},
            [],
        )
    )
    assert steps[-1].state == "needs_human"
    assert "no form URL recorded" in steps[-1].message
    assert session.calls == []


def test_no_grant_driver_can_click_anything():
    directory = REPO_ROOT / "sgc" / "grants"
    for path in directory.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "click(" not in text, path
        assert ".click" not in text, path
    browser_text = (REPO_ROOT / "sgc" / "browser.py").read_text(encoding="utf-8")
    assert "click(" not in browser_text
    assert "stop_before_submit" in (REPO_ROOT / "sgc" / "grants" / "fill.py").read_text(
        encoding="utf-8"
    )


# ---------------------------------------------------------------------------
# The profile page
# ---------------------------------------------------------------------------


def test_profile_round_trips_text_and_documents(client, store):
    store.document_docs = [
        {"name": "letter.pdf", "path": "Fundraising/grants/letter.pdf"},
        {"name": "budget.pdf", "path": "Fundraising/grants/budget.pdf"},
    ]
    body = client.get("/money/grants/profile").text
    assert "<h1>Grant profile</h1>" in body
    assert "letter.pdf" in body
    assert "What a fill will be offered" in body

    response = client.post(
        "/money/grants/profile",
        data={
            "mission": "We build software for nonprofits.",
            "narrative": "One weekend, many teams.",
            "budget": "Everything goes to the event.",
            "outcomes": "11 campaigns shipped.",
            "document": ["Fundraising/grants/letter.pdf"],
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/money/grants/profile?saved=1"
    saved = store.profile()
    assert saved["mission"] == "We build software for nonprofits."
    assert saved["documents"] == [
        {"name": "letter.pdf", "path": "Fundraising/grants/letter.pdf"}
    ]
    body = client.get("/money/grants/profile?saved=1").text
    assert "Grant profile saved" in body
    assert "We build software for nonprofits." in body


def test_profile_route_is_not_mistaken_for_a_grant_slug(client):
    response = client.get("/money/grants/profile")
    assert response.status_code == 200
    assert "Grant profile" in response.text


# ---------------------------------------------------------------------------
# Empty states, the detail page and the schema
# ---------------------------------------------------------------------------


def test_empty_calendar_explains_itself(client):
    empty = FakeGrantStore([])
    client.app.dependency_overrides[get_grant_store] = lambda: empty
    body = client.get("/money/grants").text
    assert "No grants yet" in body
    assert "grants seed" in body
    assert 'class="ltile ' not in body
    assert "0 open" in body


def test_detail_shows_what_the_form_asks_and_the_answers(client):
    body = client.get("/money/grants/becu").text
    assert "<h1>BECU Foundation</h1>" in body
    assert "What the form asks" in body
    assert "Legal name" in body
    assert "Project narrative" in body
    assert "501(c)(3) letter" in body
    assert "What will be typed" in body
    assert "Test GiveCamp" in body
    assert "facts.yaml" in body
    assert "Run log" in body
    assert "facts.yaml has no street address yet" in body
    report = client.get("/money/grants/teeem-progress-report").text
    assert "reporting obligation, not an application" in report
    assert "report_due → reported" in report
    assert 'id="run-panel"' not in report


def test_unknown_grant_is_a_styled_404(client):
    response = client.get("/money/grants/nope")
    assert response.status_code == 404
    assert "Page not found" in response.text


def test_the_nav_grants_link_is_active(client):
    body = client.get("/money/grants").text
    assert '<a class="nav-item active" href="/money/grants">' in body


def test_schema_defines_the_grants_collection_and_its_indexes():
    spec = COLLECTIONS["grants"]
    names = {index.name: index for index in spec.indexes}
    assert names["ix_grant_slug"].unique
    assert names["ix_grant_due"].keys == (("due_date", 1),)
    assert names["ix_grant_status"].keys == (("status", 1),)
    assert spec.enums["kind"][0] == "application"
    assert "report" in spec.enums["kind"]
    assert "overdue" in spec.enums["status"]
    required = spec.validator["$jsonSchema"]["required"]
    for field in ("slug", "funder", "kind", "due_date", "status"):
        assert field in required


def test_repo_helpers_group_and_compute_overdue_offline():
    rows = grant_rows()
    december = grants_repo.due_in_month(2026, 12, rows)
    assert {row["slug"] for row in december} == {"becu", "medina", "stale"}
    late = grants_repo.overdue(TEST_TODAY, rows)
    assert [row["slug"] for row in late] == ["stale"]
    assert grants_repo.effective_status(rows[0], TEST_TODAY) == "draft"
    assert grants_repo.can_transition("submitted", "awarded")
    assert not grants_repo.can_transition("awarded", "draft")
