"""PRD 47 · websites & listings tiles, runs, and the mark-posted gate.

Offline throughout: the store is an in-memory fake, the browser is a recording
fake page, and no test starts Chrome, Playwright or a network request.  The
driver tests use the real drivers against that fake page, so the "stop on a
screenshot and never click a send control" guarantee is tested, not assumed.
"""

from __future__ import annotations

import copy
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping, Optional

import pytest
from fastapi.testclient import TestClient

from app.channel_stores import (
    LISTING_PLATFORMS,
    build_tiles,
    get_channel_store,
)
from app.main import create_app
from app import channel_runs
from sgc import browser as browser_lib
from sgc import channels as channel_registry
from sgc import facts as facts_lib
from sgc.browser import BrowserUnavailable, unavailable_message
from sgc.channels.base import Step, run_sequence
from sgc.channels.benevity import BenevityDriver
from sgc.channels.idealist import IdealistDriver

REPO_ROOT = Path(__file__).resolve().parents[1]
FACTS_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "facts.yaml"


# ---------------------------------------------------------------------------
# Offline store
# ---------------------------------------------------------------------------


def make_row(
    channel_id: str,
    platform: str,
    status: str = "new",
    *,
    name: Optional[str] = None,
    priority: int = 1,
    target_url: str = "",
    copy_text: str = "",
    posted_at: Optional[datetime] = None,
    skip_reason: str = "",
) -> dict[str, Any]:
    return {
        "channel_id": channel_id,
        "campaign_slug": "volunteer-channels-2026",
        "name": name or channel_id.replace("-", " ").title(),
        "platform": platform,
        "status": status,
        "priority": priority,
        "target_url": target_url,
        "copy": {"text": copy_text},
        "posted_at": posted_at,
        "skip_reason": skip_reason,
        "last_run_at": None,
        "last_run_id": "",
    }


class FakeChannelStore:
    """The same method surface as ``app.channel_stores.ChannelStore``."""

    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = [dict(row) for row in rows]
        self.runs: dict[str, dict[str, Any]] = {}
        self.run_order: list[str] = []
        self.posted: list[str] = []
        self._sequence = 0
        self._lock = threading.RLock()

    def _next_run_id(self) -> str:
        self._sequence += 1
        return f"run{self._sequence:04d}"

    def _row(self, channel_id: str) -> Optional[dict[str, Any]]:
        for row in self.rows:
            if row["channel_id"] == channel_id:
                return row
        return None

    def tiles(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = copy.deepcopy(
                [row for row in self.rows if row["platform"] in LISTING_PLATFORMS]
            )
            runs_by_id = {
                run_id: copy.deepcopy(self.runs[run_id])
                for run_id in self.runs
                if str(self.runs[run_id].get("kind")) == "channel.run"
            }
        return build_tiles(rows, runs_by_id)

    def get(self, channel_id: str) -> Optional[dict[str, Any]]:
        row = self._row(channel_id)
        if row is None or row["platform"] not in LISTING_PLATFORMS:
            return None
        return copy.deepcopy(row)

    def begin_run(self, channel: Mapping[str, Any]) -> str:
        with self._lock:
            run_id = self._next_run_id()
            now = datetime.now(timezone.utc)
            self.runs[run_id] = {
                "_id": run_id,
                "kind": "channel.run",
                "status": "running",
                "started_at": now,
                "finished_at": None,
                "params": {
                    "channel_id": channel["channel_id"],
                    "channel_name": channel["name"],
                    "platform": channel["platform"],
                    "state": "queued",
                    "steps": [],
                    "screenshot": "",
                },
            }
            self.run_order.append(run_id)
            row = self._row(str(channel["channel_id"]))
            assert row is not None
            row["last_run_id"] = run_id
            row["last_run_at"] = now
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
            run["status"] = {
                "ready": "ok",
                "needs_human": "partial",
                "failed": "failed",
            }.get(state, "failed")
            run["finished_at"] = datetime.now(timezone.utc)
            run["counts"] = {"steps": steps}
            return True

    def run(self, run_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            run = self.runs.get(run_id)
        return copy.deepcopy(run) if run else None

    def latest_run(self) -> Optional[dict[str, Any]]:
        with self._lock:
            for run_id in reversed(self.run_order):
                run = self.runs[run_id]
                if run.get("kind") == "channel.run":
                    return copy.deepcopy(run)
        return None

    def active_run(self, channel_id: str) -> Optional[dict[str, Any]]:
        row = self._row(channel_id)
        if row is None:
            return None
        run = self.run(str(row.get("last_run_id") or ""))
        if run is not None and run["params"]["state"] in ("queued", "running"):
            return run
        return None

    def mark_posted(self, channel_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._row(channel_id)
            if row is None:
                return None
            run_id = self._next_run_id()
            now = datetime.now(timezone.utc)
            self.runs[run_id] = {
                "_id": run_id,
                "kind": "channel.mark_posted",
                "status": "ok",
                "started_at": now,
                "finished_at": now,
                "params": {"channel_id": channel_id, "by": "human"},
            }
            self.run_order.append(run_id)
            row["status"] = "posted"
            row["posted_at"] = now
            row["posted_by"] = "human"
            self.posted.append(channel_id)
            return {"channel": copy.deepcopy(row), "run_id": run_id}


class FakeDriver:
    """A driver that yields a script and never touches a browser."""

    platform = "idealist"
    needs = "form"

    def __init__(self, steps: list[Step], gate: Optional[threading.Event] = None) -> None:
        self.steps = steps
        self.gate = gate

    def run(
        self, page: Any, channel: Mapping[str, Any], facts: Any
    ) -> Iterator[Step]:
        for step in self.steps:
            if self.gate is not None:
                self.gate.wait(timeout=5)
            # Stamp at yield time, like a real driver, so the log is ordered.
            yield Step(step.state, step.message, screenshot=step.screenshot)


class FakePage:
    """Records every browser call; the only write is a screenshot."""

    def __init__(self, *, selectors: Optional[set[str]] = None, body: str = "") -> None:
        self.selectors = selectors or set()
        self.body = body
        self.calls: list[tuple[Any, ...]] = []

    def goto(self, url: str) -> None:
        self.calls.append(("goto", url))

    def exists(self, selector: str) -> bool:
        self.calls.append(("exists", selector))
        return selector in self.selectors

    def text(self, selector: str) -> str:
        return self.body

    def fill(self, selector: str, text: str) -> None:
        self.calls.append(("fill", selector, text))

    def screenshot(self, name: str) -> str:
        self.calls.append(("screenshot", name))
        return f"/tmp/{name}.png"

    def stop_before_submit(self, name: str = "listing") -> str:
        return self.screenshot(name)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


ROWS = [
    make_row(
        "idealist",
        "idealist",
        "posted",
        name="Idealist.org",
        target_url="https://www.idealist.org/",
        posted_at=datetime.now(timezone.utc),
    ),
    make_row("geekwire", "geekwire", "posted", name="GeekWire event calendar"),
    make_row("handshake", "handshake", "new", name="Handshake", priority=2),
    make_row("mlh", "mlh", "skipped", name="MLH", skip_reason="not a fit"),
    make_row("reddit-r-seattle", "reddit", "posted", name="r/Seattle"),
]


@pytest.fixture(autouse=True)
def clear_active_runs():
    """A failed test must not leave a channel reserved for the next one."""
    channel_runs._ACTIVE.clear()
    yield
    channel_runs._ACTIVE.clear()


@pytest.fixture()
def store() -> FakeChannelStore:
    return FakeChannelStore([dict(row) for row in ROWS])


@pytest.fixture()
def client(monkeypatch, store):
    monkeypatch.setenv("SGC_ENV", "test")
    application = create_app()
    application.dependency_overrides[get_channel_store] = lambda: store
    with TestClient(application) as test_client:
        yield test_client


def wait_for(predicate, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def status_of(store: FakeChannelStore, run_id: str) -> str:
    run = store.run(run_id)
    return str(((run or {}).get("params") or {}).get("state") or "")


# ---------------------------------------------------------------------------
# The grid
# ---------------------------------------------------------------------------


def test_grid_shows_every_listing_channel_and_matching_counts(client, store):
    body = client.get("/volunteers/listings").text
    assert body.count('class="ltile ') == 4
    assert "Idealist.org" in body
    assert "GeekWire event calendar" in body
    assert "Handshake" in body
    assert "r/Seattle" not in body  # a Reddit channel is not a listing site
    assert "2 of 4 posted" in body
    assert "0 need you · 1 not started · 1 skipped" in body
    assert "<h1>Websites &amp; listings</h1>" in body
    assert '<a class="nav-item active" href="/volunteers/listings">' in body
    assert body.count('<script src="/static/console.js" defer></script>') == 1
    assert 'id="run-log"' in body


def test_grid_groups_by_state_and_header_counts_match_tiles(client):
    body = client.get("/volunteers/listings").text
    assert body.count('<div class="mgroup">') == 3  # posted, new, skipped
    assert "Not started" in body and "Posted" in body and "Skipped" in body
    assert '<div class="mgh">' in body


def test_empty_grid_explains_itself(client, monkeypatch):
    empty = FakeChannelStore([])
    client.app.dependency_overrides[get_channel_store] = lambda: empty
    body = client.get("/volunteers/listings").text
    assert 'class="empty"' in body
    assert "0 of 0 posted" in body
    assert 'class="ltile ' not in body


# ---------------------------------------------------------------------------
# Starting a run
# ---------------------------------------------------------------------------


def test_clicking_a_tile_starts_a_run_and_the_tile_shows_running(
    client, store, monkeypatch
):
    store.rows[0]["status"] = "new"
    store.rows[0]["posted_at"] = None
    gate = threading.Event()
    driver = FakeDriver(
        [
            Step("running", "filled the title"),
            Step("ready", "the listing is filled", screenshot="/tmp/idealist.png"),
        ],
        gate=gate,
    )
    monkeypatch.setitem(channel_registry.DRIVERS, "idealist", driver)
    monkeypatch.setattr(browser_lib, "connect", lambda *args, **kwargs: FakePage())

    response = client.post("/channels/idealist/run")
    assert response.status_code == 202, response.text
    payload = response.json()
    assert payload["status"] == "queued"
    run_id = payload["run_id"]
    assert wait_for(lambda: status_of(store, run_id) == "running")

    body = client.get("/volunteers/listings").text
    assert 'class="ltile running"' in body
    assert "running" in body
    assert store.run(run_id)["params"]["channel_id"] == "idealist"
    assert store.get("idealist")["status"] == "new"  # a run never posts
    assert store.get("idealist")["last_run_id"] == run_id

    gate.set()
    assert wait_for(lambda: status_of(store, run_id) == "ready")
    detail = client.get(f"/channels/idealist/run/{run_id}").json()
    assert detail["status"] == "ready"
    assert [step["state"] for step in detail["steps"]] == [
        "running",
        "running",
        "ready",
    ]
    assert [step["time"] for step in detail["steps"]] == sorted(
        step["time"] for step in detail["steps"]
    )
    assert detail["screenshot"] == "/tmp/idealist.png"
    assert detail["tile"]["state"] == "ready"
    assert detail["actions"][0]["label"] == "Mark posted"

    body = client.get("/volunteers/listings").text
    assert 'class="ltile waiting"' in body
    assert "ready to post" in body
    assert 'class="rstep ok"' in body
    assert "the listing is filled" in body
    assert "/tmp/idealist.png" in body

    wrong_channel = client.get(f"/channels/geekwire/run/{run_id}")
    assert wrong_channel.status_code == 404


def test_form_post_without_javascript_gets_the_running_page(
    client, store, monkeypatch
):
    gate = threading.Event()
    monkeypatch.setitem(
        channel_registry.DRIVERS,
        "idealist",
        FakeDriver([Step("ready", "done")], gate=gate),
    )
    monkeypatch.setattr(browser_lib, "connect", lambda *args, **kwargs: FakePage())
    response = client.post(
        "/channels/idealist/run", headers={"accept": "text/html"}
    )
    assert response.status_code == 202
    assert 'class="ltile running"' in response.text
    assert 'id="run-log"' in response.text
    gate.set()
    assert wait_for(lambda: channel_runs.active_channel_ids() == set())


def test_a_second_click_while_running_is_a_409(client, store, monkeypatch):
    gate = threading.Event()
    driver = FakeDriver([Step("ready", "done")], gate=gate)
    monkeypatch.setitem(channel_registry.DRIVERS, "idealist", driver)
    monkeypatch.setattr(browser_lib, "connect", lambda *args, **kwargs: FakePage())
    first = client.post("/channels/idealist/run")
    assert first.status_code == 202
    second = client.post("/channels/idealist/run")
    assert second.status_code == 409
    gate.set()
    assert wait_for(lambda: status_of(store, first.json()["run_id"]) == "ready")


def test_browser_unavailable_is_a_readable_tile_not_a_500(client, store, monkeypatch):
    monkeypatch.setitem(
        channel_registry.DRIVERS, "idealist", FakeDriver([Step("ready", "never")])
    )

    def not_running(*args, **kwargs):
        raise BrowserUnavailable(unavailable_message("http://127.0.0.1:9222"))

    monkeypatch.setattr(browser_lib, "connect", not_running)
    response = client.post("/channels/handshake/run")
    assert response.status_code == 202
    run_id = response.json()["run_id"]
    assert wait_for(lambda: status_of(store, run_id) == "failed")
    detail = client.get(f"/channels/handshake/run/{run_id}").json()
    assert detail["status"] == "failed"
    assert "Chrome isn't running on :9222 — start it with" in detail["error"]
    assert "google-chrome" in detail["error"]
    body = client.get("/volunteers/listings").text
    assert 'class="ltile failed"' in body
    assert "Chrome isn&#39;t running on :9222" in body or "Chrome isn't running on :9222" in body


def test_no_driver_is_an_honest_human_step(client, store, monkeypatch):
    store.rows.append(
        make_row("eventbrite", "eventbrite", "new", name="Eventbrite", target_url="https://www.eventbrite.com/")
    )
    monkeypatch.setattr(browser_lib, "connect", lambda *args, **kwargs: FakePage())
    response = client.post("/channels/eventbrite/run")
    assert response.status_code == 202
    run_id = response.json()["run_id"]
    assert wait_for(lambda: status_of(store, run_id) == "needs_human")
    detail = client.get(f"/channels/eventbrite/run/{run_id}").json()
    message = detail["steps"][-1]["message"]
    assert "No automated driver for Eventbrite yet" in message
    assert "https://www.eventbrite.com/" in message


# ---------------------------------------------------------------------------
# Human steps and the drivers
# ---------------------------------------------------------------------------


def test_geekwire_captcha_yields_needs_human_and_stops(client, store, monkeypatch):
    page = FakePage(selectors={"iframe[src*=recaptcha i]"})
    monkeypatch.setattr(browser_lib, "connect", lambda *args, **kwargs: page)
    response = client.post("/channels/geekwire/run")
    assert response.status_code == 202
    run_id = response.json()["run_id"]
    assert wait_for(lambda: status_of(store, run_id) == "needs_human")
    detail = client.get(f"/channels/geekwire/run/{run_id}").json()
    assert detail["steps"][-1]["state"] == "needs_human"
    assert "reCAPTCHA" in detail["steps"][-1]["message"]
    assert [step["state"] for step in detail["steps"]].count("needs_human") == 1
    assert page.calls[-1][0] == "screenshot"
    assert store.get("geekwire")["status"] == "posted"  # status stays the human's
    body = client.get("/volunteers/listings").text
    assert 'class="ltile waiting"' in body
    assert 'chip st-amber' in body


def test_benevity_login_wall_explains_the_next_step():
    page = FakePage(selectors={"input[type=password]"})
    channel = make_row("benevity", "benevity", "new", name="Benevity")
    steps = list(run_sequence(BenevityDriver(), page, channel, facts_lib.load_facts()))
    assert steps[-1].state == "needs_human"
    assert "Benevity needs a login" in steps[-1].message
    assert "press Resume" in steps[-1].message
    assert page.calls[-1][0] == "screenshot"


def test_idealist_driver_stops_on_a_screenshot_and_never_clicks():
    page = FakePage(selectors={"input[name=title]", "textarea[name=description]"})
    channel = make_row("idealist", "idealist", "new", name="Idealist.org")
    steps = list(run_sequence(IdealistDriver(), page, channel, facts_lib.load_facts()))
    assert steps[-1].state == "ready"
    assert page.calls[-1][0] == "screenshot"
    assert not [call for call in page.calls if call[0] == "click"]
    assert [call[0] for call in page.calls].count("fill") == 2


def test_no_listing_driver_clicks_a_send_control_and_the_grep_is_clean():
    directory = REPO_ROOT / "sgc" / "channels"
    for path in directory.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        # §8: the only place "submit" may appear is the helper's own name.
        for line in text.splitlines():
            if "submit" in line:
                assert "stop_before_submit" in line, f"{path}: {line}"
        assert not re.search(
            r"click\s*\([^)]*(?:submit|publish|post)", text, re.IGNORECASE
        ), path
        assert "click(" not in text, path
    browser_text = (REPO_ROOT / "sgc" / "browser.py").read_text(encoding="utf-8")
    assert "click(" not in browser_text


# ---------------------------------------------------------------------------
# The human confirmation, the JSON and the copy
# ---------------------------------------------------------------------------


def test_mark_posted_is_a_separate_human_action(client, store):
    response = client.post("/channels/idealist/mark-posted", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/volunteers/listings?posted=idealist"
    row = store.get("idealist")
    assert row["status"] == "posted"
    assert row["posted_by"] == "human"
    kinds = [run["kind"] for run in store.runs.values()]
    assert "channel.mark_posted" in kinds
    body = client.get("/volunteers/listings?posted=idealist").text
    assert "Marked posted" in body
    assert "Idealist.org" in body
    assert 'class="ltile posted"' in body


def test_copy_reuses_channel_copy_then_composes_from_facts(client, store, monkeypatch):
    monkeypatch.setenv("SGC_FACTS_PATH", str(FACTS_FIXTURE))
    facts_lib.clear_cache()
    generated = client.get("/channels/handshake/copy").json()
    assert generated["source"] == "facts.yaml"
    assert "Test GiveCamp 2031" in generated["title"]
    assert "dates announced soon" in generated["body"]
    assert "venue announced soon" in generated["body"]
    assert generated["url"] == "https://example.test"

    for row in store.rows:
        if row["channel_id"] == "idealist":
            row["copy"] = {"text": "come build with us"}
    stored = client.get("/channels/idealist/copy").json()
    assert stored["source"] == "channel copy (volunteer campaign)"
    assert stored["body"] == "come build with us"


def test_unknown_channel_and_run_are_404_json(client):
    assert client.post("/channels/nope/run").status_code == 404
    assert client.get("/channels/nope/copy").status_code == 404
    assert client.get("/channels/idealist/run/nope").status_code == 404
