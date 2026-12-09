"""PRD 48 · communities grid, action matrix, copy limits and the outcome gate.

Offline throughout: the store is an in-memory fake, the browser is a recording
fake page, and no test starts Chrome, Playwright or a network request.  The one
live test at the bottom uses the repository's ``test_db`` fixture, which skips
when no local ``sgc_test`` database is available and only ever drops that
database.

The driver tests use the real Reddit and Meetup composers against the fake page,
so "fills the composer and never presses the control" is tested, not assumed.
"""

from __future__ import annotations

import copy
import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping, Optional

import pytest
import yaml
from fastapi.testclient import TestClient

from app import channel_runs
from app.community_stores import (
    CommunityStore,
    build_tiles,
    display_state,
    filter_tiles,
    get_community_store,
    history_item,
    recorded_outcome,
)
from app.main import create_app
from sgc import browser as browser_lib
from sgc import channels as channel_registry
from sgc import facts as facts_lib
from sgc.channels.base import Step, run_sequence
from sgc.channels.meetup import MeetupDriver
from sgc.channels.reddit import RedditDriver
from sgc.communities import (
    action_for,
    manual_steps,
    mark_error,
    why_manual,
)
from sgc.copywriter import compose, fit
from sgc.facts import load_facts
from sgc.repo import channels as channels_repo
from sgc.repo import runs as runs_repo

REPO_ROOT = Path(__file__).resolve().parents[1]
FACTS_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "facts.yaml"
COMMUNITIES_FIXTURE = (
    Path(__file__).resolve().parent / "fixtures" / "communities.json"
)


# ---------------------------------------------------------------------------
# Offline store
# ---------------------------------------------------------------------------


def fixture_rows() -> list[dict[str, Any]]:
    """The 17 rooms in the mockup, with fixture timestamps parsed to datetimes."""
    data = json.loads(COMMUNITIES_FIXTURE.read_text(encoding="utf-8"))
    rows: list[dict[str, Any]] = []
    for raw in data["channels"]:
        row = copy.deepcopy(raw)
        posted = row.get("posted_at")
        if isinstance(posted, str):
            row["posted_at"] = datetime.fromisoformat(posted)
        row.setdefault("copy", {})
        row.setdefault("notes", [])
        row.setdefault("last_run_id", "")
        rows.append(row)
    return rows


class FakeCommunityStore:
    """The same method surface as ``app.community_stores.CommunityStore``."""

    def __init__(self, rows: Optional[list[dict[str, Any]]] = None) -> None:
        self.rows = [dict(row) for row in (rows if rows is not None else fixture_rows())]
        self.runs: dict[str, dict[str, Any]] = {}
        self.run_order: list[str] = []
        self._sequence = 0
        self._lock = threading.RLock()

    # -- helpers ----------------------------------------------------------

    def _next_run_id(self) -> str:
        self._sequence += 1
        return f"run{self._sequence:04d}"

    def _row(self, channel_id: str) -> Optional[dict[str, Any]]:
        for row in self.rows:
            if row.get("channel_id") == channel_id:
                return row
        return None

    def _record(
        self,
        kind: str,
        params: Mapping[str, Any],
        *,
        state: Optional[str] = None,
        status: str = "ok",
    ) -> str:
        now = datetime.now(timezone.utc)
        run_id = self._next_run_id()
        self.runs[run_id] = {
            "_id": run_id,
            "kind": kind,
            "status": status,
            "started_at": now,
            "finished_at": now,
            "params": {"state": state or "ok", **params},
        }
        self.run_order.append(run_id)
        return run_id

    def _runs_for(self, channel_id: str) -> list[dict[str, Any]]:
        return [
            run
            for run in self.runs.values()
            if str((run.get("params") or {}).get("channel_id") or "") == channel_id
        ]

    # -- reads ------------------------------------------------------------

    def tiles(self, platform: str = "all") -> list[dict[str, Any]]:
        with self._lock:
            rows = copy.deepcopy(self.rows)
            runs_by_id = {
                str(run.get("_id")): copy.deepcopy(run)
                for run in self.runs.values()
                if run.get("kind") == "community.run"
            }
        return filter_tiles(build_tiles(rows, runs_by_id), platform)

    def get(self, channel_id: str) -> Optional[dict[str, Any]]:
        row = self._row(channel_id)
        return copy.deepcopy(row) if row is not None else None

    def run(self, run_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            run = self.runs.get(run_id)
        if run is None or run.get("kind") != "community.run":
            return None
        return copy.deepcopy(run)

    def latest_run(self) -> Optional[dict[str, Any]]:
        with self._lock:
            for run_id in reversed(self.run_order):
                run = self.runs[run_id]
                if run.get("kind") == "community.run":
                    return copy.deepcopy(run)
        return None

    def active_run(self, channel_id: str) -> Optional[dict[str, Any]]:
        row = self._row(channel_id)
        if row is None:
            return None
        run = self.runs.get(str(row.get("last_run_id") or ""))
        if run is not None and str(run["params"].get("state")) in ("queued", "running"):
            return copy.deepcopy(run)
        return None

    def history(self, channel_id: str, limit: int = 12) -> list[dict[str, Any]]:
        runs = sorted(
            self._runs_for(channel_id),
            key=lambda run: (run["started_at"], run["_id"]),
            reverse=True,
        )[:limit]
        return [history_item(run) for run in runs]

    # -- the browser runner's write surface -------------------------------

    def begin_run(self, channel: Mapping[str, Any]) -> str:
        with self._lock:
            run_id = self._next_run_id()
            now = datetime.now(timezone.utc)
            self.runs[run_id] = {
                "_id": run_id,
                "kind": "community.run",
                "status": "running",
                "started_at": now,
                "finished_at": None,
                "params": {
                    "channel_id": channel["channel_id"],
                    "channel_name": channel["name"],
                    "platform": channel["platform"],
                    "action": action_for(channel),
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

    # -- human actions ----------------------------------------------------

    def regenerate_copy(
        self, channel_id: str, facts: Optional[Any] = None
    ) -> Optional[dict[str, Any]]:
        row = self._row(channel_id)
        if row is None:
            return None
        result = compose(row, facts or load_facts())
        stored = dict(row.get("copy") or {})
        stored.update(
            {
                "text": result["text"],
                "title": result["title"],
                "length": result["length"],
                "limit": result["limit"],
                "truncated": result["truncated"],
                "warning": result["warning"],
            }
        )
        row["copy"] = stored
        self._record(
            "community.copy",
            {
                "channel_id": channel_id,
                "channel_name": row.get("name"),
                "platform": row.get("platform"),
                "action": "regenerate_copy",
                "length": result["length"],
                "limit": result["limit"],
                "truncated": result["truncated"],
            },
        )
        return dict(result)

    def mark(
        self, channel_id: str, status: str, reason: str = "", url: str = ""
    ) -> Optional[dict[str, Any]]:
        row = self._row(channel_id)
        if row is None:
            return None
        error = mark_error(status, reason, url)
        if error:
            raise ValueError(error)
        run_id = self._record(
            "community.mark",
            {
                "channel_id": channel_id,
                "channel_name": row.get("name"),
                "platform": row.get("platform"),
                "action": f"mark_{status}",
                "reason": reason.strip(),
                "posted_url": url.strip(),
                "outcome": status,
            },
        )
        row["status"] = status
        row["outcome_reason"] = reason.strip()
        row["posted_url"] = url.strip() if status == "posted" else ""
        if status == "posted":
            row["posted_at"] = datetime.now(timezone.utc)
        return {"channel": copy.deepcopy(row), "run_id": run_id}


# ---------------------------------------------------------------------------
# Fake browser
# ---------------------------------------------------------------------------


class FakePage:
    """Records every browser call; ``fill`` only writes into the recording."""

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

    def stop_before_submit(self, name: str = "community") -> str:
        return self.screenshot(name)

    def close(self) -> None:
        self.calls.append(("close",))


class FakeDriver:
    """A driver that yields a script and never touches a browser."""

    platform = "reddit"
    needs = "composer"

    def __init__(self, steps: list[Step]) -> None:
        self.steps = steps

    def run(
        self, page: Any, channel: Mapping[str, Any], facts: Any
    ) -> Iterator[Step]:
        for step in self.steps:
            yield Step(step.state, step.message, screenshot=step.screenshot)


def wait_for(predicate, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def clear_active_runs():
    """A failed test must not leave a room reserved for the next one."""
    channel_runs._ACTIVE.clear()
    yield
    channel_runs._ACTIVE.clear()


@pytest.fixture()
def store() -> FakeCommunityStore:
    return FakeCommunityStore()


@pytest.fixture()
def client(monkeypatch, store):
    monkeypatch.setenv("SGC_ENV", "test")
    application = create_app()
    application.dependency_overrides[get_community_store] = lambda: store
    with TestClient(application) as test_client:
        yield test_client


def runs_of_kind(store: FakeCommunityStore, kind: str) -> list[dict[str, Any]]:
    return [run for run in store.runs.values() if run.get("kind") == kind]


def tile_by_id(store: FakeCommunityStore, channel_id: str) -> dict[str, Any]:
    return next(tile for tile in store.tiles("all") if tile["channel_id"] == channel_id)


def long_facts(monkeypatch, tmp_path) -> Path:
    """A facts file whose event name pushes the composed copy over 300 chars."""
    data = yaml.safe_load(FACTS_FIXTURE.read_text(encoding="utf-8"))
    data["event"]["name"] = "Test GiveCamp " + ("and community builders " * 15)
    target = tmp_path / "facts.yaml"
    target.write_text(yaml.safe_dump(data), encoding="utf-8")
    monkeypatch.setenv("SGC_FACTS_PATH", str(target))
    facts_lib.clear_cache()
    return target


# ---------------------------------------------------------------------------
# §7.1 The grid and its platform filter
# ---------------------------------------------------------------------------


def test_grid_renders_seventeen_tiles_and_platform_counts(client):
    body = client.get("/volunteers/communities").text
    assert '<h1>Communities</h1>' in body
    assert body.count('class="ltile ') == 17
    assert "All 17" in body
    assert "Reddit 7" in body
    assert "Meetup 6" in body
    assert "Discord 4" in body
    assert "Other 0" in body
    assert "5 of 17 done" in body
    assert "3 ready to draft · 4 need a human" in body
    assert '<a class="nav-item active" href="/volunteers/communities">' in body
    assert body.count('<script src="/static/console.js" defer></script>') == 1


@pytest.mark.parametrize(
    "platform,expected",
    [("all", 17), ("reddit", 7), ("meetup", 6), ("discord", 4), ("other", 0)],
)
def test_platform_filter_shows_only_that_platform(client, platform, expected):
    body = client.get(f"/volunteers/communities?platform={platform}").text
    assert body.count('class="ltile ') == expected
    assert f'<a class="on" href="/volunteers/communities?platform={platform}">' in body


def test_filtered_counts_match_the_filtered_view(client):
    body = client.get("/volunteers/communities?platform=reddit").text
    assert "2 of 7 done" in body
    assert "1 ready to draft · 0 need a human · 2 rejected" in body
    assert 'class="ltile ' in body
    # The segment counts stay the totals; they describe the filter, not the view.
    assert "Reddit 7" in body
    assert "All 17" in body


def test_other_segment_covers_linkedin_and_slack_style_rooms(client):
    rows = fixture_rows() + [
        {
            "channel_id": "linkedin-seattle-tech",
            "campaign_slug": "volunteer-communities-2026",
            "name": "Seattle Tech LinkedIn",
            "platform": "linkedin",
            "status": "new",
            "priority": 18,
            "target_url": "https://www.linkedin.com/groups/",
            "notes": [{"text": "Request to join the group; the mods approve posts."}],
            "copy": {},
        },
        {
            "channel_id": "slack-seattle-dev",
            "campaign_slug": "volunteer-communities-2026",
            "name": "Seattle Dev Slack",
            "platform": "other",
            "status": "new",
            "priority": 19,
            "target_url": "",
            "notes": [{"text": "Read the pinned rules and post in #jobs."}],
            "copy": {},
        },
    ]
    store = FakeCommunityStore(rows)
    client.app.dependency_overrides[get_community_store] = lambda: store
    body = client.get("/volunteers/communities?platform=other").text
    assert body.count('class="ltile ') == 2
    assert "LinkedIn · group post" in body
    assert "Community · manual post" in body
    assert "Other 2" in body
    for channel_id in ("linkedin-seattle-tech", "slack-seattle-dev"):
        tile = tile_by_id(store, channel_id)
        assert tile["state"] == "manual"
        assert tile["action"]["label"] == "Steps"


def test_unknown_filter_falls_back_to_all(client):
    assert client.get("/volunteers/communities?platform=nope").text.count(
        'class="ltile '
    ) == 17


def test_empty_grid_explains_itself(client, monkeypatch):
    empty = FakeCommunityStore([])
    client.app.dependency_overrides[get_community_store] = lambda: empty
    body = client.get("/volunteers/communities").text
    assert 'class="empty"' in body
    assert "0 of 0 done" in body
    assert 'class="ltile ' not in body
    assert 'id="manual-steps"' not in body


# ---------------------------------------------------------------------------
# §7.2 / §7.3 / §7.4 The action matrix
# ---------------------------------------------------------------------------


def test_action_for_is_a_matrix_by_platform():
    assert action_for({"platform": "reddit"}) == "post_reddit"
    assert action_for({"platform": "meetup", "notes": []}) == "dm_meetup"
    assert (
        action_for(
            {"platform": "meetup", "notes": [{"text": "Messaging disabled."}]}
        )
        == "manual_steps"
    )
    assert action_for({"platform": "discord"}) == "manual_steps"
    assert action_for({"platform": "linkedin"}) == "manual_steps"
    assert action_for({"platform": "other"}) == "manual_steps"


def test_why_manual_names_the_reason_for_every_manual_platform():
    for platform in ("discord", "linkedin", "other"):
        assert why_manual({"platform": platform})
    assert "disabled" in why_manual(
        {"platform": "meetup", "notes": [{"text": "Messaging disabled."}]}
    )


def test_subreddit_tile_offers_draft_and_post(client):
    body = client.get("/volunteers/communities").text
    tile = tile_by_id(FakeCommunityStore(fixture_rows()), "reddit-r-seattle")
    assert tile["action"]["label"] == "Draft & post"
    assert tile["action"]["kind"] == "run"
    assert 'action="/volunteers/communities/reddit-r-seattle/run"' in body
    assert "Draft &amp; post" in body
    assert 'data-run-form' in body

    detail = client.get("/volunteers/communities/reddit-r-seattle").text
    assert "Draft &amp; post" in detail


def test_reddit_driver_fills_title_and_body_and_never_presses_the_button():
    page = FakePage(selectors={"textarea[name=title]", "textarea[name=text]"})
    channel = {
        "channel_id": "r-test",
        "name": "r/Test",
        "platform": "reddit",
        "target_url": "https://www.reddit.com/r/Test/",
        "notes": [],
        "copy": {},
    }
    facts = facts_lib.load_facts(FACTS_FIXTURE)
    steps = list(run_sequence(RedditDriver(), page, channel, facts))
    assert steps[-1].state == "ready"
    assert page.calls[0][0] == "goto"
    assert page.calls[0][1] == "https://www.reddit.com/r/Test/submit"
    fills = [call for call in page.calls if call[0] == "fill"]
    assert [call[1] for call in fills] == ["textarea[name=title]", "textarea[name=text]"]
    assert fills[1][2].startswith("Test GiveCamp 2031")
    assert page.calls[-1][0] == "screenshot"
    assert not [call for call in page.calls if call[0] in ("click", "press")]
    # The browser helper has no control to press: the final button is the human's.
    assert not hasattr(browser_lib.BrowserSession, "click")


def test_reddit_weekly_thread_opens_the_thread_and_pastes_a_comment():
    page = FakePage(selectors={"div[contenteditable=true]"})
    channel = {
        "channel_id": "r-seattle-test",
        "name": "r/Seattle",
        "platform": "reddit",
        "target_url": "https://www.reddit.com/r/Seattle/",
        "notes": [
            {
                "text": "Weekly thread only. This week: "
                "https://www.reddit.com/r/Seattle/comments/abc123/weekly_thread/"
            }
        ],
        "copy": {},
    }
    facts = facts_lib.load_facts(FACTS_FIXTURE)
    steps = list(run_sequence(RedditDriver(), page, channel, facts))
    assert steps[-1].state == "ready"
    assert page.calls[0] == (
        "goto",
        "https://www.reddit.com/r/Seattle/comments/abc123/weekly_thread/",
    )
    fills = [call for call in page.calls if call[0] == "fill"]
    assert len(fills) == 1
    assert fills[0][1] == "div[contenteditable=true]"


def test_meetup_driver_fills_the_message_box_and_stops():
    page = FakePage(selectors={"textarea[name=message]"})
    channel = {
        "channel_id": "meetup-test",
        "name": "Seattle DevOps",
        "platform": "meetup",
        "target_url": "https://www.meetup.com/",
        "notes": [],
        "copy": {},
    }
    steps = list(run_sequence(MeetupDriver(), page, channel, facts_lib.load_facts(FACTS_FIXTURE)))
    assert steps[-1].state == "ready"
    assert page.calls[0] == ("goto", "https://www.meetup.com/")
    assert [call for call in page.calls if call[0] == "fill"]
    assert page.calls[-1][0] == "screenshot"


def test_meetup_messaging_disabled_tile_is_skipped_and_emails(client):
    store = FakeCommunityStore(fixture_rows())
    client.app.dependency_overrides[get_community_store] = lambda: store
    tile = tile_by_id(store, "meetup-seattle-js")
    assert tile["state"] == "skipped"
    assert tile["label"] == "skipped · messaging disabled"
    assert tile["action"]["label"] == "Email organizer"
    assert tile["action"]["href"].startswith("mailto:organizer@example.test?")

    body = client.get("/volunteers/communities").text
    assert "skipped · messaging disabled" in body
    assert "Email organizer" in body

    # No automation is attempted: the run route refuses and writes no run.
    before = len(store.runs)
    response = client.post("/volunteers/communities/meetup-seattle-js/run")
    assert response.status_code == 409
    assert "done by hand" in response.json()["error"]
    assert len(store.runs) == before


def test_discord_tile_shows_numbered_steps_and_a_copy_button(client):
    store = FakeCommunityStore(fixture_rows())
    client.app.dependency_overrides[get_community_store] = lambda: store
    tile = tile_by_id(store, "discord-uw-cse")
    assert tile["state"] == "manual"
    assert tile["label"] == "manual"
    assert tile["action"]["label"] == "Steps"
    assert tile["action"]["kind"] == "link"
    assert tile["action"]["href"] == "/volunteers/communities/discord-uw-cse"
    assert "never" not in tile["description"].lower()

    body = client.get("/volunteers/communities").text
    assert 'id="manual-steps"' in body
    assert 'class="steps"' in body
    assert body.count("<li>Join UW CSE") == 1
    assert "Copy text" in body
    assert "data-copy" in body
    assert "Draft &amp; post" not in body.split('id="manual-steps"')[1]

    detail = client.get("/volunteers/communities/discord-uw-cse").text
    assert 'class="steps"' in detail
    assert "#opportunities" in detail
    assert "Copy text" in detail
    assert "Draft &amp; post" not in detail
    assert "Done by hand" not in detail


def test_manual_steps_come_from_the_room_record():
    channel = {
        "name": "UW CSE",
        "platform": "discord",
        "target_url": "",
        "notes": [{"text": "Join the server and read the rules. Post in #opportunities."}],
    }
    steps = manual_steps(channel)
    assert len(steps) == 4
    assert "UW CSE" in steps[0]
    assert "#opportunities" in steps[0]


# ---------------------------------------------------------------------------
# §7.5 Rejection needs a reason and the tile shows it
# ---------------------------------------------------------------------------


def test_rejected_without_a_reason_is_refused_and_writes_nothing(client, store):
    before_runs = len(store.runs)
    response = client.post("/channels/reddit-r-seattle/mark", data={"status": "rejected"})
    assert response.status_code == 422
    assert "needs a reason" in response.json()["error"]
    assert store.get("reddit-r-seattle")["status"] == "new"
    assert len(store.runs) == before_runs


def test_posted_without_a_url_is_refused(client, store):
    response = client.post("/channels/reddit-r-seattle/mark", data={"status": "posted"})
    assert response.status_code == 422
    assert "live URL" in response.json()["error"]
    assert store.get("reddit-r-seattle")["status"] == "new"


def test_marking_rejected_stores_the_reason_and_the_tile_shows_it(client, store):
    reason = "moderators removed the test post"
    response = client.post(
        "/channels/reddit-r-seattle/mark",
        data={"status": "rejected", "reason": reason},
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "rejected"
    row = store.get("reddit-r-seattle")
    assert row["status"] == "rejected"
    assert row["outcome_reason"] == reason

    body = client.get("/volunteers/communities").text
    assert 'class="ltile failed"' in body
    assert reason in body
    assert "chip st-red" in body

    detail = client.get("/volunteers/communities/reddit-r-seattle").text
    assert reason in detail
    assert "Marked rejected" in detail


def test_marking_posted_stores_the_live_url(client, store):
    response = client.post(
        "/channels/meetup-seattle-devops/mark",
        data={"status": "posted", "url": "https://www.meetup.com/messages/123"},
    )
    assert response.status_code == 200
    row = store.get("meetup-seattle-devops")
    assert row["status"] == "posted"
    assert row["posted_url"] == "https://www.meetup.com/messages/123"
    tile = tile_by_id(store, "meetup-seattle-devops")
    assert tile["state"] == "posted"
    assert tile["action"]["href"] == "https://www.meetup.com/messages/123"


def test_mark_validation_sentences():
    assert mark_error("posted", "", "") != ""
    assert mark_error("rejected", "", "") != ""
    assert mark_error("skipped", "", "") != ""
    assert mark_error("posted", "", "https://example.test/p") == ""
    assert mark_error("rejected", "removed", "") == ""
    assert mark_error("nope", "x", "") != ""


# ---------------------------------------------------------------------------
# §7.6 Copy limits and the warning
# ---------------------------------------------------------------------------


def test_fit_trims_at_a_sentence_or_word_end():
    text = "One sentence. " * 20
    trimmed, cut = fit(text, 30)
    assert cut is True
    assert len(trimmed) <= 30
    assert trimmed.startswith("One sentence.")
    short, not_cut = fit("Short.", 30)
    assert (short, not_cut) == ("Short.", False)
    assert fit("anything", None) == ("anything", False)


def test_compose_respects_the_reddit_title_cap_and_warns(monkeypatch, tmp_path):
    long_facts(monkeypatch, tmp_path)
    copy = compose({"channel_id": "r", "platform": "reddit", "notes": []})
    assert copy["title_limit"] == 300
    assert len(copy["title"]) <= 300
    assert copy["truncated"] is True
    assert "300" in copy["warning"]


def test_compose_respects_the_discord_body_cap_and_warns(monkeypatch, tmp_path):
    long_facts(monkeypatch, tmp_path)
    copy = compose({"channel_id": "d", "platform": "discord", "notes": []})
    assert copy["limit"] == 300
    assert len(copy["body"]) <= 300
    assert copy["truncated"] is True
    assert "300" in copy["warning"]
    assert "≤300 chars" in copy["rules"]


def test_compose_uses_the_rooms_no_links_rule():
    channel = {
        "channel_id": "r",
        "platform": "reddit",
        "notes": [{"text": "No links in the body."}],
    }
    body = compose(channel)["body"]
    assert "seattlegivecamp.org" not in body
    assert "profile" in body
    assert "no links in body" in compose(channel)["rules"]


def test_regenerate_stores_the_fitted_copy_and_warns(client, store, monkeypatch, tmp_path):
    long_facts(monkeypatch, tmp_path)
    response = client.post("/channels/discord-uw-cse/copy")
    assert response.status_code == 200
    payload = response.json()
    assert payload["truncated"] is True
    assert len(payload["body"]) <= 300
    stored = store.get("discord-uw-cse")["copy"]
    assert stored["text"] == payload["body"]
    assert stored["warning"]

    detail = client.get("/volunteers/communities/discord-uw-cse").text
    assert "Length limit." in detail
    assert "≤300 chars" in detail


def test_regenerate_without_a_limit_does_not_warn(client, store):
    response = client.post("/channels/reddit-r-seattle/copy")
    assert response.status_code == 200
    payload = response.json()
    assert payload["truncated"] is False
    assert payload["warning"] == ""


# ---------------------------------------------------------------------------
# §7.7 Every action writes one run row
# ---------------------------------------------------------------------------


def test_every_action_writes_one_run_with_the_channel_and_action(client, store, monkeypatch):
    monkeypatch.setitem(
        channel_registry.DRIVERS,
        "reddit",
        FakeDriver([Step("ready", "the post is staged", screenshot="/tmp/r.png")]),
    )
    monkeypatch.setattr(browser_lib, "connect", lambda *a, **k: FakePage())

    assert client.post("/channels/reddit-r-seattle/copy").status_code == 200
    started = client.post("/volunteers/communities/reddit-r-seattle/run")
    assert started.status_code == 202
    run_id = started.json()["run_id"]
    assert wait_for(
        lambda: str((store.run(run_id) or {}).get("params", {}).get("state")) == "ready"
    )
    marked = client.post(
        "/channels/reddit-r-seattle/mark",
        data={"status": "posted", "url": "https://www.reddit.com/r/Seattle/"},
    )
    assert marked.status_code == 200

    kinds = [run["kind"] for run in store.runs.values()]
    assert kinds.count("community.copy") == 1
    assert kinds.count("community.run") == 1
    assert kinds.count("community.mark") == 1
    for run in store.runs.values():
        assert run["params"]["channel_id"] == "reddit-r-seattle"
        assert run["params"]["action"]
    assert store.run(run_id)["params"]["action"] == "post_reddit"


def test_a_run_stages_the_composer_and_does_not_post(client, store, monkeypatch):
    page = FakePage()
    monkeypatch.setitem(
        channel_registry.DRIVERS,
        "reddit",
        FakeDriver(
            [
                Step("running", "filled the title and the body"),
                Step("ready", "the post is staged in Chrome", screenshot="/tmp/x.png"),
            ]
        ),
    )
    monkeypatch.setattr(browser_lib, "connect", lambda *a, **k: page)
    response = client.post(
        "/volunteers/communities/reddit-r-seattle/run",
        headers={"accept": "text/html"},
    )
    assert response.status_code == 202
    run = store.latest_run()
    assert wait_for(
        lambda: str(store.run(run["_id"])["params"]["state"]) == "ready"
    )
    assert store.get("reddit-r-seattle")["status"] == "new"  # the human's field
    detail = client.get(f"/volunteers/communities/reddit-r-seattle/run/{run['_id']}")
    assert detail.status_code == 200
    payload = detail.json()
    assert payload["status"] == "ready"
    assert payload["action"] == "post_reddit"
    assert payload["tile"]["state"] == "ready"
    assert payload["actions"][0]["label"] == "Record outcome"
    assert not [call for call in page.calls if call[0] in ("click", "press")]


def test_a_second_click_while_running_is_refused(client, monkeypatch, store):
    gate = threading.Event()

    class SlowDriver(FakeDriver):
        def run(self, page, channel, facts):
            gate.wait(timeout=5)
            yield Step("ready", "staged")

    monkeypatch.setitem(channel_registry.DRIVERS, "reddit", SlowDriver([]))
    monkeypatch.setattr(browser_lib, "connect", lambda *a, **k: FakePage())
    first = client.post("/volunteers/communities/reddit-r-seattle/run")
    assert first.status_code == 202
    second = client.post("/volunteers/communities/reddit-r-seattle/run")
    assert second.status_code == 409
    gate.set()
    assert wait_for(lambda: channel_runs.active_channel_ids() == set())


def test_browser_unavailable_is_a_readable_failed_run(client, store, monkeypatch):
    def not_running(*args, **kwargs):
        raise browser_lib.BrowserUnavailable(
            browser_lib.unavailable_message("http://127.0.0.1:9222")
        )

    monkeypatch.setattr(browser_lib, "connect", not_running)
    response = client.post("/volunteers/communities/reddit-r-seattle/run")
    assert response.status_code == 202
    run_id = response.json()["run_id"]
    assert wait_for(
        lambda: str((store.run(run_id) or {}).get("params", {}).get("state"))
        == "failed"
    )
    payload = client.get(
        f"/volunteers/communities/reddit-r-seattle/run/{run_id}"
    ).json()
    assert payload["status"] == "failed"
    assert "Chrome isn't running on :9222 — start it with" in payload["error"]


def test_run_status_rejects_a_run_for_another_room(client, store, monkeypatch):
    monkeypatch.setitem(
        channel_registry.DRIVERS, "reddit", FakeDriver([Step("ready", "staged")])
    )
    monkeypatch.setattr(browser_lib, "connect", lambda *a, **k: FakePage())
    run_id = client.post("/volunteers/communities/reddit-r-seattle/run").json()["run_id"]
    assert wait_for(
        lambda: str((store.run(run_id) or {}).get("params", {}).get("state")) == "ready"
    )
    response = client.get(f"/volunteers/communities/discord-uw-cse/run/{run_id}")
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# Detail page, history and 404s
# ---------------------------------------------------------------------------


def test_detail_shows_rules_copy_and_history(client, store):
    store.mark("reddit-r-seattle", "skipped", reason="weekly thread only")
    body = client.get("/volunteers/communities/reddit-r-seattle").text
    assert "<h1>r/Seattle</h1>" in body
    assert "Weekly thread only" in body
    assert "Marked skipped" in body
    assert "weekly thread only" in body
    assert 'id="room-copy"' in body
    assert "Regenerate" in body
    assert "Record outcome" in body


def test_detail_shows_an_imported_outcome_as_history(client):
    body = client.get("/volunteers/communities/reddit-r-webdev").text
    assert "Recorded rejected" in body
    assert "removed by moderators" in body
    assert recorded_outcome({"status": "new", "platform": "reddit"}) is None


def test_detail_shows_the_stored_copy_from_the_campaign(client, store):
    row = store.get("reddit-r-seattlewa")
    stored = row["copy"]["text"]
    assert stored
    body = client.get("/volunteers/communities/reddit-r-seattlewa").text
    assert "channel copy" in body
    assert "About 30 of us spend a weekend pairing" in body


def test_unknown_room_is_a_styled_404(client):
    response = client.get("/volunteers/communities/nope")
    assert response.status_code == 404
    assert "Page not found" in response.text


def test_unknown_room_writes_are_404_json(client):
    assert client.post("/volunteers/communities/nope/run").status_code == 404
    assert (
        client.post("/channels/nope/mark", data={"status": "skipped", "reason": "x"})
        .status_code
        == 404
    )
    assert client.post("/channels/nope/copy").status_code == 404


def test_history_item_describes_each_action():
    now = datetime.now(timezone.utc)
    mark = {
        "_id": "run1",
        "kind": "community.mark",
        "status": "ok",
        "started_at": now,
        "params": {"action": "mark_rejected", "reason": "removed by moderators"},
    }
    item = history_item(mark)
    assert item["label"] == "Marked rejected"
    assert item["tone"] == "warn"
    assert "removed by moderators" in item["detail"]

    copy_run = {
        "_id": "run2",
        "kind": "community.copy",
        "status": "ok",
        "started_at": now,
        "params": {"action": "regenerate_copy", "length": 264, "limit": 300, "truncated": True},
    }
    item = history_item(copy_run)
    assert item["label"] == "Regenerated the copy"
    assert "264 characters" in item["detail"]
    assert "trimmed" in item["detail"]


def test_display_state_keeps_a_recorded_rejection_over_a_failed_run():
    row = {"status": "rejected", "platform": "reddit"}
    failed = {
        "status": "failed",
        "params": {"state": "failed", "steps": []},
    }
    assert display_state(row, failed) == "rejected"


# ---------------------------------------------------------------------------
# Live store (skipped unless a local sgc_test database is reachable)
# ---------------------------------------------------------------------------


def test_live_store_writes_one_run_per_action_and_persists_the_outcome(test_db):
    channels_repo.upsert_seed(
        {
            "channel_id": "prd48-live",
            "campaign_slug": "volunteer-communities-2026",
            "name": "r/PRD48",
            "platform": "reddit",
            "status": "new",
            "priority": 1,
            "target_url": "https://www.reddit.com/r/PRD48/",
            "notes": [{"text": "Weekly thread only."}],
        }
    )
    store = CommunityStore()
    assert store.get("prd48-live") is not None

    store.mark("prd48-live", "rejected", reason="removed by moderators")
    row = store.get("prd48-live")
    assert row["status"] == "rejected"
    assert row["outcome_reason"] == "removed by moderators"

    copy_result = store.regenerate_copy("prd48-live")
    assert copy_result is not None
    assert store.get("prd48-live")["copy"]["text"]

    run_id = store.begin_run(store.get("prd48-live"))
    store.finish_run(run_id, "ready", "/tmp/prd48.png", 2)
    assert store.run(run_id) is not None

    kinds = sorted(run["kind"] for run in runs_repo.list_for_channel("prd48-live"))
    assert kinds == ["community.copy", "community.mark", "community.run"]
    history = store.history("prd48-live")
    assert [item["label"] for item in history] == [
        "Draft & post",
        "Regenerated the copy",
        "Marked rejected",
    ]
