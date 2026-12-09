"""PRD 54 · the assistant: a chat in the corner that shows the plan first.

Everything here is offline.  The routes are exercised through a ``TestClient``
whose campaign, roster, plan and audit dependencies are the in-memory fakes from
``conftest.py``; the executor still calls the *real* routes through
``httpx.ASGITransport``, so an apply is a real four-step round trip and a real
undo.  The template copy writes into a temporary ``SGC_TEMPLATES_DIR``.

The demo campaign members below are fixture data, labelled as such: the
``tests/fixtures/campaigns.json`` rows gain a materialised list so the documented
sentence has a list to copy.  Nothing here is a production number.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.assistant_stores import get_audit_log, get_plan_store
from app.campaign_stores import get_campaign_store
from app.main import create_app
from app.roster_stores import (
    get_notes_store,
    get_organizations_store,
    get_people_store,
)
from sgc import templates_store
from sgc.assistant import guards, ops, planner
from sgc.facts import load_facts

#: The PRD's sentence, word for word (§7.2).
DOCUMENTED = "make me a new campaign but copy the 2026 template and volunteers"

CAMPAIGNS_ROUTE = "/volunteers/campaigns"


# ---------------------------------------------------------------------------
# Doubles for the two assistant stores (nothing opens a connection)
# ---------------------------------------------------------------------------


class FakePlanStore:
    """The ``settings``-backed plan store, in memory."""

    def __init__(self) -> None:
        self.plans: dict[str, dict[str, Any]] = {}

    def get(self, plan_id: str) -> dict[str, Any] | None:
        plan = self.plans.get(str(plan_id or ""))
        return copy.deepcopy(plan) if plan is not None else None

    def save(self, plan: dict[str, Any]) -> dict[str, Any]:
        self.plans[str(plan["id"])] = copy.deepcopy(plan)
        return plan

    def update(self, plan_id: str, **values: Any) -> dict[str, Any] | None:
        plan = self.plans.get(str(plan_id or ""))
        if plan is None:
            return None
        plan.update(values)
        return plan


class FakeAudit:
    """The ``runs`` rows the routes write, in memory."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def record(self, kind, params, counts, error=None):  # noqa: ANN001 - test double
        self.rows.append(
            {"kind": kind, "params": params, "counts": counts, "error": error}
        )
        return f"run-{len(self.rows)}"


@pytest.fixture()
def plans() -> FakePlanStore:
    return FakePlanStore()


@pytest.fixture()
def audit() -> FakeAudit:
    return FakeAudit()


@pytest.fixture()
def campaign_store(campaign_store, tmp_path, monkeypatch):
    """The fixture campaigns, with a materialised list and a template file.

    The members are fixture rows (``p0001``…) that match
    ``tests/fixtures/roster_people.csv``; they are not production data.  The
    student-groups campaign gains the list, template and send records §7.6's
    confirmation has to name.
    """
    monkeypatch.setenv("SGC_TEMPLATES_DIR", str(tmp_path))
    (tmp_path / "tpl-volunteer-info.html").write_text(
        "<html><body><p>Hello {{first_name}}</p></body></html>", encoding="utf-8"
    )
    (tmp_path / "tpl-student-groups.html").write_text(
        "<html><body><p>Student groups</p></body></html>", encoding="utf-8"
    )
    rows = {row["slug"]: row for row in campaign_store.rows}
    rows["volunteers-2026"]["members"] = [
        {"kind": "person", "id": "p0001"},
        {"kind": "person", "id": "p0002"},
        {"kind": "person", "id": "p0003"},
    ]
    rows["volunteers-2026"]["people"] = 3
    rows["student-groups"].update(
        {
            "list_id": "list-student-clubs",
            "list_name": "Student clubs",
            "template_id": "tpl-student-groups",
            "template_name": "Student groups",
            "people": 7,
        }
    )
    campaign_store.sends["student-groups"] = ["sent"] * 7
    return campaign_store


@pytest.fixture()
def client(
    monkeypatch,
    campaign_store,
    people_store,
    organizations_store,
    notes_store,
    plans,
    audit,
):
    monkeypatch.setenv("SGC_ENV", "test")
    monkeypatch.delenv("SGC_LLM_URL", raising=False)
    application = create_app()
    application.dependency_overrides[get_campaign_store] = lambda: campaign_store
    application.dependency_overrides[get_people_store] = lambda: people_store
    application.dependency_overrides[get_organizations_store] = (
        lambda: organizations_store
    )
    application.dependency_overrides[get_notes_store] = lambda: notes_store
    application.dependency_overrides[get_plan_store] = lambda: plans
    application.dependency_overrides[get_audit_log] = lambda: audit
    with TestClient(application) as test_client:
        yield test_client


def ask(client: TestClient, message: str = DOCUMENTED, route: str = CAMPAIGNS_ROUTE, **extra):
    return client.post(
        "/assistant/ask", json={"message": message, "route": route, **extra}
    )


def apply(client: TestClient, plan_id: str, *, confirm: bool = False):
    return client.post(
        "/assistant/apply", json={"plan_id": plan_id, "confirm": confirm}
    )


def undo(client: TestClient, plan_id: str):
    return client.post("/assistant/undo", json={"plan_id": plan_id})


def expected_name(source: str = "2026 volunteers") -> str:
    """``2026 volunteers`` -> the event year the facts file names, not a literal."""
    year = load_facts().event.year
    return f"{year} volunteers"


# ---------------------------------------------------------------------------
# §7.2 · the documented sentence is a four-step plan
# ---------------------------------------------------------------------------


def test_the_documented_sentence_plans_exactly_four_steps(campaign_store, people_store):
    planned = planner.plan(
        DOCUMENTED,
        route=CAMPAIGNS_ROUTE,
        store=campaign_store,
        people=people_store,
    )
    assert [step["op"] for step in planned["plan"]] == [
        "create_campaign",
        "copy_list_from",
        "copy_template_from",
        "set_delivery",
    ]
    create = planned["plan"][0]
    assert create["name"] == expected_name()
    assert create["kind"] == "volunteer_recruitment"
    assert planned["plan"][1]["source"] == "volunteers-2026"
    assert len(planned["plan"][1]["members"]) == 3
    assert planned["plan"][2]["template"] == "tpl-volunteer-info"
    assert planned["plan"][3]["interval_seconds"] == 600
    assert planned["confirm"] is False
    assert planned["apply_label"] == "Create draft campaign"
    # Nothing was written to reach a plan.
    assert campaign_store.writes == []


def test_ask_stores_the_plan_and_writes_no_campaign(client, campaign_store, plans):
    response = ask(client)
    assert response.status_code == 200
    body = response.json()
    assert len(body["plan"]) == 4
    assert body["plan_id"] in plans.plans
    assert plans.plans[body["plan_id"]]["applied"] is False
    # The campaign store was only read.
    assert campaign_store.writes == []
    assert not any(
        row.get("slug") == expected_name().lower().replace(" ", "-")
        for row in campaign_store.rows
    )


# ---------------------------------------------------------------------------
# §7.3 · the plan card says "copies, not links" and "draft"
# ---------------------------------------------------------------------------


def test_the_plan_states_the_copies_are_copies_and_the_state_is_draft(client):
    body = ask(client).json()
    assert "Draft state" in body["plan"][0]["detail"]
    assert "Copies, not links" in body["note"]
    assert "draft" in body["plan"][0]["detail"].lower()
    for step in body["plan"]:
        assert step["summary"]
        assert step["ic"]
    # The three display pieces the card draws: header count, note, two buttons.
    assert len(body["plan"]) == 4
    assert body["apply_label"] and body["confirm"] is False


# ---------------------------------------------------------------------------
# §7.4 / §7.5 · apply through the real routes, then undo as a unit
# ---------------------------------------------------------------------------


def test_apply_runs_the_four_ops_and_returns_the_new_campaign_link(
    client, campaign_store, audit
):
    body = ask(client).json()
    plan_id = body["plan_id"]

    applied = apply(client, plan_id)
    assert applied.status_code == 200
    result = applied.json()
    assert result["ok"] is True and result["status"] == "ok"
    assert [step["op"] for step in result["results"]] == [
        "create_campaign",
        "copy_list_from",
        "copy_template_from",
        "set_delivery",
    ]
    assert all(step["ok"] for step in result["results"])
    slug = result["campaign"]["slug"]
    assert slug == expected_name().lower().replace(" ", "-")
    assert result["campaign"]["url"] == f"/volunteers/campaigns/{slug}"
    assert result["undo"] is True
    assert result["card"]["badge"] == "draft"

    created = next(row for row in campaign_store.rows if row["slug"] == slug)
    assert [member["id"] for member in created["members"]] == ["p0001", "p0002", "p0003"]
    assert created["template_id"] == "tpl-volunteer-info-copy"
    assert created["delivery"]["interval_seconds"] == 600
    assert created["status"] == "draft"
    assert [row["kind"] for row in audit.rows] == ["assistant.apply"]
    assert audit.rows[0]["params"]["ops"][0] == "create_campaign"


def test_undo_reverses_the_four_ops_and_leaves_the_source_alone(
    client, campaign_store, audit
):
    source = next(row for row in campaign_store.rows if row["slug"] == "volunteers-2026")
    source_members = copy.deepcopy(source["members"])
    source_template = source["template_id"]
    source_body = templates_store.read("tpl-volunteer-info")

    plan_id = ask(client).json()["plan_id"]
    slug = apply(client, plan_id).json()["campaign"]["slug"]

    undone = undo(client, plan_id)
    assert undone.status_code == 200
    body = undone.json()
    assert body["ok"] is True and body["undone"] is True
    assert not any(row["slug"] == slug for row in campaign_store.rows)
    # The source list and template are exactly what they were.
    assert source["members"] == source_members
    assert source["template_id"] == source_template
    assert templates_store.read("tpl-volunteer-info") == source_body
    # The inverse ran in reverse order: remove the copied people, then delete.
    assert [step["op"] for step in body["results"]] == [
        "remove_people",
        "delete_campaign",
    ]
    assert [row["kind"] for row in audit.rows] == ["assistant.apply", "assistant.undo"]
    # The copied template file has no delete route in the app, so it stays.
    assert templates_store.exists("tpl-volunteer-info-copy")
    # A second undo is refused rather than silently repeated.
    assert undo(client, plan_id).status_code == 409


# ---------------------------------------------------------------------------
# §7.6 · delete is a confirm plan naming the counts and what survives
# ---------------------------------------------------------------------------


def test_delete_names_the_send_records_and_what_survives(client):
    body = ask(client, "delete the student groups campaign").json()
    assert len(body["plan"]) == 1
    step = body["plan"][0]
    assert step["op"] == "delete_campaign"
    assert body["confirm"] is True
    assert "7 send records" in step["detail"]
    assert "Student clubs" in step["detail"] and "(7 people)" in step["detail"]
    assert "Student groups" in step["detail"]
    assert "cannot be undone" in body["note"]


def test_delete_does_not_run_until_it_is_confirmed(client, campaign_store):
    body = ask(client, "delete the student groups campaign").json()
    plan_id = body["plan_id"]

    refused = apply(client, plan_id)
    assert refused.status_code == 409
    assert refused.json()["code"] == "confirmation_required"
    assert any(row["slug"] == "student-groups" for row in campaign_store.rows)

    deleted = apply(client, plan_id, confirm=True)
    assert deleted.status_code == 200
    assert deleted.json()["ok"] is True
    assert deleted.json()["card"]["badge"] == "deleted"
    assert not any(row["slug"] == "student-groups" for row in campaign_store.rows)
    # A delete is permanent: there is no inverse to offer.
    assert deleted.json()["undo"] is False
    assert undo(client, plan_id).status_code == 409


# ---------------------------------------------------------------------------
# §7.7 · nothing sends, ever
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(guards.FORBIDDEN_OPS))
def test_every_forbidden_op_is_refused_with_422(name):
    with pytest.raises(guards.GuardError) as caught:
        guards.validate_op({"op": name})
    error = caught.value
    assert error.status_code == 422
    assert error.code == "human_action"
    assert "that is a human action" in str(error)


@pytest.mark.parametrize(
    "message",
    [
        "send the campaign now",
        "submit the Murdock form",
        "post this to r/Seattle",
        "approve the campaign",
    ],
)
def test_a_request_to_do_a_human_action_is_refused_with_422(client, message):
    response = ask(client, message)
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "human_action"
    assert "that is a human action" in body["error"]
    assert body["reply"]


def test_a_stored_plan_cannot_smuggle_a_forbidden_op_past_apply(
    client, campaign_store, plans
):
    plan_id = "deadbeefdeadbeef"
    plans.plans[plan_id] = {
        "id": plan_id,
        "route": CAMPAIGNS_ROUTE,
        "section": "volunteers.campaigns",
        "steps": [{"op": "send", "campaign": "volunteers-2026"}],
        "applied": False,
    }
    response = apply(client, plan_id, confirm=True)
    assert response.status_code == 422
    assert "that is a human action" in response.json()["error"]
    assert campaign_store.writes == []


def test_a_model_answer_is_validated_and_never_executed(client, monkeypatch, campaign_store):
    monkeypatch.setenv("SGC_LLM_URL", "http://127.0.0.1:9/v1/chat/completions")
    monkeypatch.setattr(
        planner,
        "ask_model",
        lambda *args, **kwargs: {
            "reply": "I queued it for you.",
            "plan": [{"op": "send", "campaign": "volunteers-2026"}],
        },
    )
    assert planner.model_configured() is True
    response = ask(client, "send the campaign")
    assert response.status_code == 422
    assert response.json()["code"] == "human_action"
    assert campaign_store.writes == []


def test_a_model_answer_that_fails_the_op_schema_is_rejected(client, monkeypatch):
    monkeypatch.setenv("SGC_LLM_URL", "http://127.0.0.1:9/v1/chat/completions")
    monkeypatch.setattr(
        planner,
        "ask_model",
        lambda *args, **kwargs: {
            "reply": "Here you go.",
            "plan": [{"op": "rename_campaign", "campaign": "volunteers-2026"}],
        },
    )
    response = ask(client, "rename it please")
    assert response.status_code == 422
    assert response.json()["code"] == "missing_param"


def test_a_model_answer_that_passes_validation_is_only_a_plan(client, monkeypatch, plans):
    monkeypatch.setenv("SGC_LLM_URL", "http://127.0.0.1:9/v1/chat/completions")
    monkeypatch.setattr(
        planner,
        "ask_model",
        lambda *args, **kwargs: {
            "reply": "Rename it to 2027 drive.",
            "plan": [
                {
                    "op": "rename_campaign",
                    "campaign": "volunteers-2026",
                    "name": "2027 volunteer drive",
                }
            ],
        },
    )
    response = ask(client, "rename it please")
    assert response.status_code == 200
    body = response.json()
    assert body["plan"][0]["op"] == "rename_campaign"
    assert body["plan_id"] in plans.plans
    assert plans.plans[body["plan_id"]]["applied"] is False


def test_the_operations_have_no_sending_verb():
    assert guards.FORBIDDEN_OPS == {"send", "submit", "post_channel", "approve"}
    assert not (set(ops.OP_SPECS) & guards.FORBIDDEN_OPS)


# ---------------------------------------------------------------------------
# §7.8 · rule mode covers the documented intents, and says what it can do
# ---------------------------------------------------------------------------


def test_rename_this_campaign_to_a_new_name(campaign_store, people_store):
    planned = planner.plan(
        "rename this campaign to 2027 volunteer drive",
        route=CAMPAIGNS_ROUTE,
        store=campaign_store,
        people=people_store,
        context_ids=["volunteers-2026"],
    )
    step = planned["plan"][0]
    assert step["op"] == "rename_campaign"
    assert step["name"] == "2027 volunteer drive"
    assert step["previous_name"] == "2026 volunteers"
    assert "never the same object" in step["detail"]


def test_duplicate_the_alumni_campaign(campaign_store, people_store):
    planned = planner.plan(
        "duplicate 2026 alumni for next year",
        route=CAMPAIGNS_ROUTE,
        store=campaign_store,
        people=people_store,
    )
    assert planned["plan"][0]["op"] == "duplicate_campaign"
    assert planned["plan"][0]["source"] == "alumni-2026"
    assert "Shared, not copied" in planned["note"]


def test_add_people_matches_the_roster_before_adding(campaign_store, people_store):
    planned = planner.plan(
        "Add these people from this email: person001@example.org, "
        "person002@example.org, nobody@example.org",
        route=CAMPAIGNS_ROUTE,
        store=campaign_store,
        people=people_store,
        context_ids=["volunteers-2026"],
    )
    step = planned["plan"][0]
    assert step["op"] == "add_people"
    assert [person["id"] for person in step["people"]] == ["p0001", "p0002"]
    assert "not found" in planned["reply"]


def test_change_the_interval_keeps_the_previous_pace_for_undo(campaign_store, people_store):
    planned = planner.plan(
        "make it 5 minutes apart",
        route=CAMPAIGNS_ROUTE,
        store=campaign_store,
        people=people_store,
        context_ids=["volunteers-2026"],
    )
    step = planned["plan"][0]
    assert step["op"] == "set_delivery"
    assert step["interval_seconds"] == 300
    assert step["previous"]["interval_seconds"] == 600


def test_a_question_is_answered_without_a_plan(campaign_store, people_store):
    planned = planner.plan(
        "who has not been asked yet?",
        route=CAMPAIGNS_ROUTE,
        store=campaign_store,
        people=people_store,
        context_ids=["volunteers-2026"],
    )
    assert "plan" not in planned
    assert "2026 volunteers" in planned["reply"]


def test_an_unrecognised_request_names_the_capabilities(client):
    response = ask(client, "paint the office green")
    assert response.status_code == 200
    body = response.json()
    assert "plan" not in body
    assert "I can't do that yet — here is what I can do here" in body["reply"]
    assert "rename a campaign" in body["reply"]
    assert "delete a campaign" in body["reply"]


def test_the_capability_question_answers_with_the_section_list(client):
    body = ask(client, "What can I do here?").json()
    assert "plan" not in body
    assert "On Volunteers → Campaigns I can" in body["reply"]


# ---------------------------------------------------------------------------
# §7.9 · the assistant is scoped by the screen it was asked from
# ---------------------------------------------------------------------------


def test_a_campaign_op_is_not_planned_on_the_grants_screen(client):
    response = ask(client, DOCUMENTED, route="/money/grants")
    assert response.status_code == 200
    body = response.json()
    assert "plan" not in body
    assert "Nothing on this screen yet" in body["reply"]
    assert "Volunteers → Campaigns" in body["reply"]


def test_a_stored_plan_is_refused_when_its_route_is_out_of_scope(client, plans):
    plan_id = "deadbeefdeadbeef"
    plans.plans[plan_id] = {
        "id": plan_id,
        "route": "/money/grants",
        "section": "volunteers.campaigns",
        "steps": [
            {
                "op": "rename_campaign",
                "campaign": "volunteers-2026",
                "name": "Nope",
            }
        ],
        "applied": False,
    }
    response = apply(client, plan_id, confirm=True)
    assert response.status_code == 422
    assert response.json()["code"] == "out_of_scope"


def test_the_executor_refuses_a_path_outside_the_section():
    assert ops.path_allowed("volunteers.campaigns", "/campaigns/x/rename")
    assert ops.path_allowed("volunteers.campaigns", "/templates/x/duplicate")
    assert not ops.path_allowed("volunteers.campaigns", "/money/grants/x/fill")
    with pytest.raises(guards.GuardError) as caught:
        guards.assert_path("volunteers.campaigns", "/money/grants/x/fill")
    assert caught.value.code == "out_of_scope"


# ---------------------------------------------------------------------------
# §7.1 · the button is on every screen (the geometry is browser-checked)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path", ["/volunteers", CAMPAIGNS_ROUTE, "/volunteers/campaigns/volunteers-2026", "/settings/facts"]
)
def test_every_screen_carries_the_ask_button(client, path):
    body = client.get(path).text
    assert 'id="assistant-fab"' in body
    assert '<span class="sp" aria-hidden="true">✦</span><span class="lb">Ask</span>' in body
    assert 'id="assistant-drawer" hidden' in body
    assert 'class="drawer"' in body
    assert 'class="dh"' in body and 'class="db"' in body and 'class="df"' in body
    assert "knows the current screen" in body
    assert body.count('<script src="/static/console.js" defer></script>') == 1


def test_the_404_screen_carries_it_too(client):
    body = client.get("/nope").text
    assert 'id="assistant-fab"' in body
    assert 'id="assistant-drawer" hidden' in body


def test_the_assistant_routes_are_post_only(client):
    assert client.get("/assistant/ask").status_code == 405
    assert client.get("/assistant/apply").status_code == 405
    assert client.get("/assistant/undo").status_code == 405


# ---------------------------------------------------------------------------
# The edges of the two stored-plan verbs
# ---------------------------------------------------------------------------


def test_an_empty_message_is_refused(client):
    response = client.post("/assistant/ask", json={"message": "  ", "route": CAMPAIGNS_ROUTE})
    assert response.status_code == 422
    assert response.json()["code"] == "empty_message"


def test_an_unknown_plan_id_is_404(client):
    assert apply(client, "aaaaaaaaaaaaaaaa").status_code == 404
    assert undo(client, "aaaaaaaaaaaaaaaa").status_code == 404


def test_apply_twice_is_refused(client):
    plan_id = ask(client).json()["plan_id"]
    assert apply(client, plan_id).status_code == 200
    second = apply(client, plan_id)
    assert second.status_code == 409
    assert second.json()["code"] == "already_applied"


def test_undo_before_apply_is_refused(client):
    plan_id = ask(client).json()["plan_id"]
    response = undo(client, plan_id)
    assert response.status_code == 409
    assert response.json()["code"] == "not_applied"
