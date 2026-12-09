"""PRD 46 · campaign pipeline: state machine, pace, claims, worker.

Every test here is offline.  The worker takes a fake sender and an in-memory
ledger, the route tests use the ``FakeCampaignStore`` from ``conftest.py`` and a
temporary template directory, and the claim test uses a dict-backed collection
with the same unique ``event_key`` rule as ``outreach``.  No SMTP, no network,
no live database.
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Optional

import pytest
from fastapi.testclient import TestClient
from pymongo.errors import DuplicateKeyError

from app.campaign_stores import get_campaign_store
from app.main import create_app
from app.worker import SenderError, Worker, format_dry_run
from fixtures.fake_sender import FakeSender
from sgc import pipeline
from sgc.claim import claim, claim_key

GOOD_TEMPLATE = """<!DOCTYPE html>
<html><body>
<p>Hi {{first_name}},</p>
<p>When: {{event_dates}}<br>Where: {{venue_line}}</p>
<p><a href="{{signup_link}}">Confirm</a></p>
<p><a href="{{unsubscribe_url}}">Unsubscribe</a></p>
</body></html>"""

BAD_TEMPLATE = """<!DOCTYPE html>
<html><body>
<p>Hi {{first_name}},</p>
<p>Join us on October 15, 2027 at 123 Main Street.</p>
<p><a href="{{unsubscribe_url}}">Unsubscribe</a></p>
</body></html>"""


# ---------------------------------------------------------------------------
# Offline route client
# ---------------------------------------------------------------------------


@pytest.fixture()
def client(monkeypatch, campaign_store):
    monkeypatch.setenv("SGC_ENV", "test")
    application = create_app()
    application.dependency_overrides[get_campaign_store] = lambda: campaign_store
    with TestClient(application) as test_client:
        yield test_client


@pytest.fixture()
def template_dir(tmp_path, monkeypatch):
    """A disposable template folder with one good and one bad template."""
    directory = tmp_path / "email"
    directory.mkdir()
    (directory / "good-template.html").write_text(GOOD_TEMPLATE, encoding="utf-8")
    (directory / "bad-template.html").write_text(BAD_TEMPLATE, encoding="utf-8")
    monkeypatch.setenv("SGC_TEMPLATES_DIR", str(directory))
    return directory


def _state(campaign_store: Any, slug: str, value: str) -> None:
    campaign_store._row(slug)["state"] = value


def _delivery(interval: int = 1300) -> dict[str, Any]:
    return pipeline.validate_delivery(
        interval, "08:00", "20:00", "2027-01-12"
    )


# ---------------------------------------------------------------------------
# 7.4 · the state machine table
# ---------------------------------------------------------------------------

STATE_TABLE = [
    ("draft", "submit_for_review", "needs_review"),
    ("draft", "cancel", "cancelled"),
    ("needs_review", "approve", "approved"),
    ("needs_review", "cancel", "cancelled"),
    ("approved", "start", "queued"),
    ("approved", "cancel", "cancelled"),
    ("queued", "pause", "paused"),
    ("queued", "cancel", "cancelled"),
    ("sending", "pause", "paused"),
    ("sending", "cancel", "cancelled"),
    ("paused", "resume", "queued"),
    ("paused", "cancel", "cancelled"),
    ("queued", "begin_send", "sending"),
    ("sending", "finish", "sent"),
    ("queued", "finish", "sent"),
]


@pytest.mark.parametrize(("state", "event", "target"), STATE_TABLE)
def test_state_machine_table(state, event, target):
    assert pipeline.can_transition(state, event)
    assert pipeline.next_state(state, event) == target


@pytest.mark.parametrize(
    ("state", "event"),
    [
        ("draft", "sending"),
        ("draft", "approve"),
        ("needs_review", "start"),
        ("approved", "approve"),
        ("queued", "approve"),
        ("sending", "start"),
        ("sent", "start"),
        ("cancelled", "cancel"),
    ],
)
def test_illegal_edges_have_no_target(state, event):
    assert not pipeline.can_transition(state, event)
    assert pipeline.next_state(state, event) is None


def test_worker_events_are_not_public_legal_events():
    assert pipeline.legal_events("queued") == ("pause", "cancel")
    assert pipeline.legal_events("sent") == ()
    for state in ("queued", "sending"):
        assert "begin_send" not in pipeline.legal_events(state)
        assert "finish" not in pipeline.legal_events(state)


def test_legacy_status_falls_back_to_a_pipeline_state():
    assert pipeline.current_state({"status": "draft"}) == "draft"
    assert pipeline.current_state({"status": "active"}) == "needs_review"
    assert pipeline.current_state({"status": "done"}) == "sent"
    assert pipeline.current_state({"status": "archived"}) == "cancelled"
    assert pipeline.current_state({"status": "done", "state": "paused"}) == "paused"


def test_state_strip_marks_reached_steps():
    steps = pipeline.state_steps("queued")
    assert [step["done"] for step in steps[:3]] == [True, True, True]
    assert [step["done"] for step in steps[3:]] == [False, False, False]
    assert [step["now"] for step in steps].count(True) == 1


# ---------------------------------------------------------------------------
# 7.2 · the estimate maths and the 42-day display
# ---------------------------------------------------------------------------


def test_estimate_2804_at_1300_seconds_is_42_days():
    values = pipeline.estimate(2804, 1300, ("08:00", "20:00"))
    assert values["count"] == 2804
    assert values["interval"] == 1300
    assert values["continuous_hours"] == 1012.6
    assert values["windowed_days"] == 82.2
    assert pipeline.format_duration(values["continuous_hours"]) == "42 days"


@pytest.mark.parametrize(
    ("count", "interval", "hours", "days"),
    [
        (128, 600, 21.3, 1.4),
        (344, 120, 11.5, 0.5),
    ],
)
def test_estimate_other_paces(count, interval, hours, days):
    values = pipeline.estimate(count, interval, ("08:00", "20:00"))
    assert values["continuous_hours"] == hours
    assert values["windowed_days"] == days


def test_estimate_rejects_a_zero_interval():
    with pytest.raises(ValueError):
        pipeline.estimate(10, 0, ("08:00", "20:00"))


def test_human_interval_keeps_seconds_and_human_terms():
    assert pipeline.human_interval(600) == "10 min"
    assert pipeline.human_interval(1300) == "21 min 40 s"
    assert pipeline.human_interval(45) == "45 s"


def test_delivery_view_prints_42_days_for_2804_rows():
    campaign = {
        "slug": "nonprofits-2026",
        "name": "Nonprofit outreach 2026",
        "state": "approved",
        "delivery": _delivery(1300),
    }
    view = pipeline.delivery_view(
        campaign,
        {"will_send": 2804},
        None,
        now=datetime(2026, 12, 8, 19, 0, tzinfo=timezone.utc),
    )
    assert view["count"] == 2804
    assert view["interval_seconds"] == 1300
    assert view["interval_human"] == "21 min 40 s"
    assert view["continuous_label"] == "42 days"
    assert view["windowed_label"] == "82 days"
    assert view["window_label"] == "08:00–20:00"
    assert view["start_label"] == "12 Jan 2027"
    assert view["finish_label"].startswith("04 Apr 2027")

    small = pipeline.delivery_view(
        {"slug": "small", "name": "Small", "state": "draft", "delivery": _delivery(600)},
        {"will_send": 2},
        None,
        now=datetime(2026, 12, 8, 19, 0, tzinfo=timezone.utc),
    )
    assert small["continuous_label"] == "20m"
    assert small["windowed_label"] == "10m"


# ---------------------------------------------------------------------------
# 7.1 · Tab 3 shows the three fields, both figures, and recalculates
# ---------------------------------------------------------------------------


def test_tab_three_shows_seconds_human_window_start_and_both_figures(
    client, campaign_store
):
    row = campaign_store._row("volunteers-2026")
    row["state"] = "approved"
    row["delivery"] = _delivery(1300)
    campaign_store.will_send_override = 2804

    body = client.get("/volunteers/campaigns/volunteers-2026?tab=3").text
    assert 'name="interval_seconds"' in body
    assert 'value="1300"' in body
    assert "21 min 40 s" in body
    assert 'name="window_start"' in body and 'value="08:00"' in body
    assert 'name="start_at"' in body and 'value="2027-01-12"' in body
    assert "42 days" in body
    assert "82 days" in body
    assert "42.19" not in body
    assert "continuous" in body and "windowed" in body
    assert "12 Jan 2027" in body
    assert 'data-live-estimate="' in body
    assert 'class="js-calc"' in body


def test_tab_three_recalculates_from_the_edited_fields(client, campaign_store):
    row = campaign_store._row("volunteers-2026")
    row["state"] = "approved"
    row["delivery"] = _delivery(1300)
    campaign_store.will_send_override = 2804

    body = client.get(
        "/volunteers/campaigns/volunteers-2026?tab=3"
        "&interval_seconds=600&window_start=09:00&window_end=17:00"
    ).text
    assert "42 days" not in body
    assert "19 days" in body
    assert "08:00–20:00" not in body
    assert "09:00–17:00" in body


def test_estimate_endpoint_returns_the_four_numbers(client, campaign_store):
    campaign_store.will_send_override = 2804
    response = client.get(
        "/campaigns/volunteers-2026/estimate?interval_seconds=1300"
        "&window_start=08:00&window_end=20:00"
    )
    assert response.status_code == 200
    assert response.json() == {
        "count": 2804,
        "interval": 1300,
        "continuous_hours": 1012.6,
        "windowed_days": 82.2,
    }


def test_estimate_endpoint_refuses_a_bad_interval(client):
    response = client.get("/campaigns/volunteers-2026/estimate?interval_seconds=10")
    assert response.status_code == 422
    assert response.json()["code"] == "invalid_estimate"


def test_estimate_endpoint_404s_for_an_unknown_campaign(client):
    response = client.get("/campaigns/no-such/estimate")
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# Delivery validation (7.1) — POST /campaigns/{slug}/delivery
# ---------------------------------------------------------------------------


def test_saving_a_pace_writes_the_campaign(client, campaign_store):
    response = client.post(
        "/campaigns/volunteers-2026/delivery",
        data={
            "interval_seconds": "1300",
            "window_start": "08:00",
            "window_end": "20:00",
            "start_at": "2027-01-12",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "tab=3" in response.headers["location"]
    delivery = campaign_store._row("volunteers-2026")["delivery"]
    assert delivery["interval_seconds"] == 1300
    assert delivery["window_start"] == "08:00"
    assert delivery["window_end"] == "20:00"
    assert isinstance(delivery["start_at"], datetime)


def test_delivery_refuses_an_interval_below_60(client, campaign_store):
    response = client.post(
        "/campaigns/volunteers-2026/delivery",
        data={
            "interval_seconds": "30",
            "window_start": "08:00",
            "window_end": "20:00",
            "start_at": "",
        },
    )
    assert response.status_code == 422
    assert "at least 60 seconds" in response.text
    assert campaign_store._row("volunteers-2026")["delivery"]["interval_seconds"] == 600


def test_delivery_refuses_a_reversed_window(client):
    response = client.post(
        "/campaigns/volunteers-2026/delivery",
        data={
            "interval_seconds": "600",
            "window_start": "20:00",
            "window_end": "08:00",
            "start_at": "",
        },
    )
    assert response.status_code == 422
    assert "before the window end" in response.text


def test_delivery_refuses_a_start_in_the_past(client):
    response = client.post(
        "/campaigns/volunteers-2026/delivery",
        data={
            "interval_seconds": "600",
            "window_start": "08:00",
            "window_end": "20:00",
            "start_at": "2000-01-01",
        },
    )
    assert response.status_code == 422
    assert "cannot be in the past" in response.text


# ---------------------------------------------------------------------------
# 7.3 · approving refuses without a template or with an error-level check
# ---------------------------------------------------------------------------


def test_approving_without_a_template_is_a_409_naming_the_gate(
    client, campaign_store
):
    row = campaign_store._row("student-groups")
    row["state"] = "needs_review"
    response = client.post(
        "/campaigns/student-groups/state", data={"event": "approve"}
    )
    assert response.status_code == 409
    assert "Approval refused" in response.text
    assert "No template is bound" in response.text
    assert campaign_store._row("student-groups")["state"] == "needs_review"


def test_approving_with_an_error_check_names_the_check(
    client, campaign_store, template_dir
):
    row = campaign_store._row("volunteers-2026")
    row["state"] = "needs_review"
    row["template_id"] = "bad-template"
    row["template_name"] = "bad-template"
    response = client.post(
        "/campaigns/volunteers-2026/state", data={"event": "approve"}
    )
    assert response.status_code == 409
    assert "Approval refused" in response.text
    assert "literal date" in response.text
    assert "hardcoded address" in response.text
    assert row["state"] == "needs_review"


def test_approval_succeeds_with_a_clean_template(client, campaign_store, template_dir):
    row = campaign_store._row("volunteers-2026")
    row["state"] = "needs_review"
    row["template_id"] = "good-template"
    row["template_name"] = "good-template"
    response = client.post(
        "/campaigns/volunteers-2026/state",
        data={"event": "approve"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert row["state"] == "approved"

    started = client.post(
        "/campaigns/volunteers-2026/state",
        data={"event": "start"},
        follow_redirects=False,
    )
    assert started.status_code == 303
    assert "tab=4" in started.headers["location"]
    assert row["state"] == "queued"


# ---------------------------------------------------------------------------
# 7.4 · an illegal transition is a 409 listing the legal events
# ---------------------------------------------------------------------------


def test_illegal_transition_lists_the_legal_events(client, campaign_store):
    response = client.post(
        "/campaigns/volunteers-2026/state", data={"event": "sending"}
    )
    assert response.status_code == 409
    assert "cannot accept" in response.text
    assert "submit_for_review" in response.text
    assert "cancel" in response.text


def test_illegal_transition_json_includes_the_legal_set(client):
    response = client.post(
        "/campaigns/volunteers-2026/state",
        json={"event": "sending"},
        headers={"accept": "application/json"},
    )
    assert response.status_code == 409
    payload = response.json()
    assert payload["code"] == "illegal_transition"
    assert payload["legal_events"] == ["submit_for_review", "cancel"]


def test_worker_events_cannot_be_fired_over_http(client, campaign_store):
    row = campaign_store._row("volunteers-2026")
    row["state"] = "sending"
    for event in ("begin_send", "finish"):
        response = client.post(
            "/campaigns/volunteers-2026/state", data={"event": event}
        )
        assert response.status_code == 409
        assert "cannot accept" in response.text
    assert row["state"] == "sending"


def test_pause_and_resume_are_the_only_events_mid_queue(client, campaign_store):
    row = campaign_store._row("volunteers-2026")
    row["state"] = "sending"
    paused = client.post(
        "/campaigns/volunteers-2026/state",
        data={"event": "pause"},
        follow_redirects=False,
    )
    assert paused.status_code == 303
    assert row["state"] == "paused"
    resumed = client.post(
        "/campaigns/volunteers-2026/state",
        data={"event": "resume"},
        follow_redirects=False,
    )
    assert resumed.status_code == 303
    assert row["state"] == "queued"


# ---------------------------------------------------------------------------
# 7.1/7.3 · window gating and the next-send arithmetic
# ---------------------------------------------------------------------------


def test_window_gating_clamps_to_the_next_opening():
    campaign = {"state": "queued", "delivery": _delivery(600)}
    before = datetime(2027, 1, 12, 7, 0)
    after = datetime(2027, 1, 12, 21, 0)
    assert pipeline.next_send_at(campaign, before) == datetime(2027, 1, 12, 8, 0)
    assert pipeline.next_send_at(campaign, after) == datetime(2027, 1, 13, 8, 0)
    assert pipeline.send_due(campaign, before) is False
    assert pipeline.send_due(campaign, after) is False
    assert pipeline.send_due(campaign, datetime(2027, 1, 12, 8, 0)) is True


def test_next_send_at_respects_start_and_interval():
    campaign = {"state": "queued", "delivery": _delivery(600)}
    start = datetime(2027, 1, 12, 8, 0)
    assert pipeline.next_send_at(campaign, start, after=None) == start
    later = pipeline.next_send_at(campaign, start, after=start)
    assert later == start + timedelta(seconds=600)
    very_late = pipeline.next_send_at(
        campaign,
        datetime(2027, 1, 12, 19, 56),
        after=datetime(2027, 1, 12, 19, 55),
    )
    assert very_late == datetime(2027, 1, 13, 8, 0)


def test_projected_send_times_wrap_at_the_window():
    campaign = {"state": "queued", "delivery": _delivery(600)}
    times = pipeline.projected_send_times(
        campaign, 2, datetime(2027, 1, 12, 20, 10)
    )
    assert times[0] == datetime(2027, 1, 13, 8, 0)
    assert times[1] == datetime(2027, 1, 13, 8, 10)


# ---------------------------------------------------------------------------
# 7.5–7.9 · the worker, with a fake sender and an in-memory ledger
# ---------------------------------------------------------------------------


def _member(number: int, *, skip: Optional[str] = None) -> dict[str, Any]:
    email = f"person{number}@example.test"
    return {
        "kind": "person",
        "id": f"p{number:04d}",
        "key": f"person:p{number:04d}",
        "name": f"Person {number}",
        "email": email,
        "email_normalized": email,
        "skip": skip,
        "skip_label": skip.replace("_", " ").capitalize() if skip else "",
    }


class FakeWorkerStore:
    """The four-method campaign surface the worker uses, in memory."""

    def __init__(self, rows: list[dict[str, Any]], *, state: str = "queued") -> None:
        self.rows = rows
        self.campaign = {
            "slug": "canary-2026",
            "name": "Canary 2026",
            "state": state,
            "status": "active",
            "delivery": _delivery(600),
        }
        self.states: list[str] = []

    def due_campaigns(self, now: datetime) -> list[dict[str, Any]]:
        if pipeline.current_state(self.campaign) in ("queued", "sending"):
            return [self.campaign]
        return []

    def audience(self, slug: str) -> dict[str, Any]:
        return {
            "rows": [dict(row) for row in self.rows],
            "will_send": sum(1 for row in self.rows if not row.get("skip")),
        }

    def render_message(self, slug: str, recipient: dict[str, Any]) -> dict[str, Any]:
        return {
            "subject": "Test subject",
            "html": f"<p>Hi {recipient['name']}</p>",
            "text": "Hi",
            "template_id": "canary",
            "template_file": "canary.html",
        }

    def set_state(self, slug: str, state: str) -> None:
        self.states.append(state)
        self.campaign["state"] = state


class FakeLedger:
    """Stand-in for ``DbLedger``: claims, results, suppressions and runs."""

    def __init__(self) -> None:
        self.claims: dict[str, dict[str, Any]] = {}
        self.results: dict[str, str] = {}
        self.suppressions: list[dict[str, Any]] = []
        self.runs: list[dict[str, Any]] = []
        self.last: dict[str, datetime] = {}
        self._lock = threading.Lock()

    def last_sent_at(self, campaign_slug: str) -> Optional[datetime]:
        return self.last.get(campaign_slug)

    def is_claimed(self, key: str) -> bool:
        return key in self.claims

    def claimed_keys(self, campaign_slug: str) -> set[str]:
        return {
            key
            for key, payload in self.claims.items()
            if payload.get("campaign_slug") == campaign_slug
        }

    def claim(self, key: str, payload: dict[str, Any]) -> Optional[int]:
        with self._lock:
            if key in self.claims:
                return None
            self.claims[key] = dict(payload)
            return len(self.claims)

    def _slug(self, key: str) -> str:
        return str(self.claims.get(key, {}).get("campaign_slug") or "")

    def mark_sent(self, key, *, message_id, provider, duration_s, at=None):
        self.results[key] = "sent"
        if at is not None:
            self.last[self._slug(key)] = at

    def mark_bounced(self, key, *, reason, provider, at=None):
        self.results[key] = "bounced"
        if at is not None:
            self.last[self._slug(key)] = at

    def mark_failed(self, key, *, reason, provider, at=None):
        self.results[key] = "failed"
        if at is not None:
            self.last[self._slug(key)] = at

    def suppress(self, email, *, reason, detail, campaign_slug):
        self.suppressions.append(
            {
                "email": email,
                "reason": reason,
                "detail": detail,
                "campaign_slug": campaign_slug,
            }
        )

    def start_run(self, params):
        self.runs.append({"params": dict(params), "status": "running", "counts": {}})
        return len(self.runs) - 1

    def finish_run(self, run_id, status, counts):
        self.runs[run_id]["status"] = status
        self.runs[run_id]["counts"] = dict(counts)


def test_worker_sends_exactly_one_per_interval():
    store = FakeWorkerStore([_member(1), _member(2), _member(3)])
    ledger = FakeLedger()
    sender = FakeSender()
    worker = Worker(store, sender, ledger=ledger)

    first = worker.run_pass(now=datetime(2027, 1, 12, 8, 0))
    assert first["sent"] == 1
    assert len(sender.sent) == 1

    too_soon = worker.run_pass(now=datetime(2027, 1, 12, 8, 5))
    assert too_soon["sent"] == 0
    assert len(sender.sent) == 1

    second = worker.run_pass(now=datetime(2027, 1, 12, 8, 10))
    assert second["sent"] == 1
    assert len(sender.sent) == 2


def test_worker_sends_none_outside_the_window():
    store = FakeWorkerStore([_member(1)])
    ledger = FakeLedger()
    sender = FakeSender()
    worker = Worker(store, sender, ledger=ledger)
    result = worker.run_pass(now=datetime(2027, 1, 12, 21, 0))
    assert result["sent"] == 0
    assert sender.sent == []
    assert ledger.claims == {}


def test_worker_refuses_to_run_without_a_sender():
    store = FakeWorkerStore([_member(1)])
    worker = Worker(store, None, ledger=FakeLedger())
    with pytest.raises(SenderError):
        worker.run_pass(now=datetime(2027, 1, 12, 8, 0))


def test_worker_advances_the_campaign_to_sending_then_sent():
    store = FakeWorkerStore([_member(1), _member(2)])
    ledger = FakeLedger()
    sender = FakeSender()
    worker = Worker(store, sender, ledger=ledger)
    worker.run_pass(now=datetime(2027, 1, 12, 8, 0))
    assert store.campaign["state"] == "sending"
    worker.run_pass(now=datetime(2027, 1, 12, 8, 10))
    assert len(sender.sent) == 2
    worker.run_pass(now=datetime(2027, 1, 12, 8, 20))
    assert store.campaign["state"] == "sent"


def test_bounce_writes_one_suppression_and_does_not_stop_the_run():
    rows = [_member(1), _member(2), _member(3)]
    store = FakeWorkerStore(rows)
    ledger = FakeLedger()
    sender = FakeSender({"person2@example.test": "bounce"})
    worker = Worker(store, sender, ledger=ledger)

    worker.run_pass(now=datetime(2027, 1, 12, 8, 0))
    worker.run_pass(now=datetime(2027, 1, 12, 8, 10))
    worker.run_pass(now=datetime(2027, 1, 12, 8, 20))

    assert len(sender.sent) == 3
    assert [item["reason"] for item in ledger.suppressions] == ["bounce"]
    assert ledger.suppressions[0]["email"] == "person2@example.test"
    assert "bounced" in ledger.results.values()
    assert store.campaign["state"] == "sent"


def test_claim_key_is_deterministic_and_40_characters():
    key = claim_key("canary-2026", "person", "p0001")
    assert key == claim_key("canary-2026", "person", "p0001")
    assert len(key) == 40
    assert key != claim_key("canary-2026", "person", "p0002")
    assert key != claim_key("other-2026", "person", "p0001")


class _FakeCollection:
    """Just enough of ``outreach`` to enforce the unique event_key."""

    def __init__(self) -> None:
        self.docs: list[dict[str, Any]] = []
        self._lock = threading.Lock()

    def insert_one(self, document: dict[str, Any]) -> SimpleNamespace:
        with self._lock:
            if any(doc["event_key"] == document["event_key"] for doc in self.docs):
                raise DuplicateKeyError("duplicate key")
            stored = dict(document)
            stored.setdefault("_id", len(self.docs) + 1)
            self.docs.append(stored)
            return SimpleNamespace(inserted_id=stored["_id"])

    def find_one(self, query: dict[str, Any], projection: Any = None) -> Any:
        for document in self.docs:
            if all(document.get(key) == value for key, value in query.items()):
                return document
        return None


class _FakeDB(dict):
    def __init__(self) -> None:
        super().__init__()
        self["outreach"] = _FakeCollection()


def test_claim_is_idempotent_and_thread_safe():
    db = _FakeDB()
    key = claim_key("canary-2026", "person", "p0001")
    payload = {
        "campaign_slug": "canary-2026",
        "channel": "email",
        "status": "queued",
        "recipient": {"email_normalized": "person1@example.test"},
    }
    assert claim(db, key, payload) is not None
    assert claim(db, key, payload) is None

    other = _FakeDB()
    results: list[Any] = []
    barrier = threading.Barrier(8)

    def race() -> None:
        barrier.wait()
        results.append(claim(other, key, payload))

    threads = [threading.Thread(target=race) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sum(1 for result in results if result is not None) == 1
    assert len(other["outreach"].docs) == 1


def test_two_workers_send_each_recipient_once():
    rows = [_member(1), _member(2), _member(3)]
    store = FakeWorkerStore(rows)
    ledger = FakeLedger()
    sender = FakeSender()
    left = Worker(store, sender, ledger=ledger)
    right = Worker(store, sender, ledger=ledger)
    clock = datetime(2027, 1, 12, 8, 0)
    for step in range(12):
        now = clock + timedelta(seconds=600 * step)
        left.run_pass(now=now)
        right.run_pass(now=now)
        if store.campaign["state"] == "sent":
            break
    sent = [message.recipient_email for message in sender.sent]
    assert sorted(sent) == sorted(row["email"] for row in rows)
    assert len(set(sent)) == len(sent) == 3


def test_restart_does_not_resend_a_claimed_recipient():
    rows = [_member(1), _member(2)]
    store = FakeWorkerStore(rows)
    ledger = FakeLedger()
    sender = FakeSender()
    first = Worker(store, sender, ledger=ledger)
    first.run_pass(now=datetime(2027, 1, 12, 8, 0))
    assert [message.recipient_email for message in sender.sent] == [
        "person1@example.test"
    ]

    restarted = Worker(store, sender, ledger=ledger)
    restarted.run_pass(now=datetime(2027, 1, 12, 8, 10))
    sent = [message.recipient_email for message in sender.sent]
    assert sent == ["person1@example.test", "person2@example.test"]


def test_every_pass_writes_one_run_row_with_the_three_counts():
    store = FakeWorkerStore([_member(1), _member(2)])
    ledger = FakeLedger()
    sender = FakeSender()
    worker = Worker(store, sender, ledger=ledger)
    worker.run_pass(now=datetime(2027, 1, 12, 8, 0))
    worker.run_pass(now=datetime(2027, 1, 12, 8, 5))
    assert len(ledger.runs) == 2
    for run in ledger.runs:
        assert {"sent", "skipped", "failed"} <= set(run["counts"])
    assert ledger.runs[0]["counts"]["sent"] == 1


def test_dry_run_reports_and_writes_nothing():
    store = FakeWorkerStore([_member(1)])
    ledger = FakeLedger()
    worker = Worker(store, None, ledger=ledger, dry_run=True)
    result = worker.run_pass(now=datetime(2027, 1, 12, 8, 0))
    assert len(result["would_send"]) == 1
    assert result["would_send"][0]["to_email"] == "person1@example.test"
    assert ledger.claims == {}
    assert ledger.runs == []
    assert store.states == []
    report = format_dry_run(result, when=datetime(2027, 1, 12, 8, 0))
    assert "would send 1 message" in report
    assert "nothing was claimed" in report


def test_dry_run_with_nothing_due_says_so():
    store = FakeWorkerStore([_member(1)], state="draft")
    worker = Worker(store, None, ledger=FakeLedger(), dry_run=True)
    result = worker.run_pass(now=datetime(2027, 1, 12, 8, 0))
    assert result["would_send"] == []
    assert "nothing would send" in format_dry_run(result)


# ---------------------------------------------------------------------------
# Tab 4 render
# ---------------------------------------------------------------------------


def test_queue_tab_renders_rows_skips_and_the_empty_run_state(client, campaign_store):
    campaign_store.audience_rows = [
        _member(1),
        _member(2, skip="contacted"),
        _member(3),
    ]
    row = campaign_store._row("volunteers-2026")
    row["state"] = "queued"
    body = client.get("/volunteers/campaigns/volunteers-2026?tab=4").text
    assert "What runs when you press Start" in body
    assert "The queue" in body
    assert "Person 1" in body
    assert "skip · contacted" in body
    assert "Worker passes" in body
    assert "No worker pass has run" in body


# ---------------------------------------------------------------------------
# The tab templates are committed and extend the campaign shell
# ---------------------------------------------------------------------------


def test_tabs_three_and_four_templates_exist():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "app" / "templates" / "campaigns"
    delivery = (root / "_delivery.html").read_text(encoding="utf-8")
    queue = (root / "_queue.html").read_text(encoding="utf-8")
    assert 'class="calc"' in delivery
    assert "Save pace" in delivery
    assert 'class="runlog"' in queue
    assert "Worker passes" in queue
