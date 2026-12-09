"""PRD 43 · campaigns: the object and its four verbs.

Route tests use the offline ``FakeCampaignStore`` from ``conftest.py``; the
repository tests use in-memory collections patched in place of the three Mongo
collections the verbs touch.  Nothing here opens a connection or the network.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Optional

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient

from app.campaign_stores import get_campaign_store
from app.main import create_app
from sgc.repo import campaigns as campaigns_repo
from sgc.repo import organizations as orgs_repo
from sgc.repo import outreach as outreach_repo
from sgc.repo import people as people_repo
from sgc.repo import runs as runs_repo
from sgc.repo.campaigns import CampaignError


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


def card_for(body: str, slug: str) -> str:
    """The one campaign card for *slug*, from its anchor to the closing tag."""
    return body.split(f'href="/volunteers/campaigns/{slug}"', 1)[1].split("</a>", 1)[0]


# ---------------------------------------------------------------------------
# 7.1 · the list shows the campaign as one bound unit
# ---------------------------------------------------------------------------


def test_list_renders_every_campaign_in_the_section(client):
    body = client.get("/volunteers/campaigns").text
    assert "Campaigns" in body
    assert 'href="/volunteers/campaigns/volunteers-2026"' in body
    assert 'href="/volunteers/campaigns/alumni-2026"' in body
    assert 'href="/volunteers/campaigns/student-groups"' in body
    # The nonprofit campaign belongs to another section and is not listed here.
    assert "Nonprofit outreach 2026" not in body


def test_each_card_binds_audience_and_template_with_a_join(client):
    body = client.get("/volunteers/campaigns").text
    card = card_for(body, "volunteers-2026")
    assert "2026 volunteers" in card
    assert "Volunteer info &amp; schedule" in card
    assert "Audience" in card and "Template" in card
    assert "⇄" in card
    assert 'class="chip st-new"' in card
    assert "128 people" in card

    done = card_for(body, "alumni-2026")
    assert "Alumni (all years)" in done
    assert "Alumni — annual invite" in done
    assert 'class="chip st-green"' in done
    assert "267 people" in done


def test_detail_shell_has_the_four_tabs_and_the_binding(client):
    body = client.get("/volunteers/campaigns/volunteers-2026").text
    for marker in (
        "<title>2026 volunteers · campaign · GiveCamp Console</title>",
        "01",
        "Audience — 128",
        "02",
        "Template",
        "03",
        "Delivery",
        "04",
        "Queue",
        "list · 128 people",
    ):
        assert marker in body
    assert "⇄" in body
    assert "class=\"vtabs\"" in body
    assert body.count('name="ct"') == 4


def test_unknown_campaign_renders_the_styled_404(client):
    response = client.get("/volunteers/campaigns/no-such-campaign")
    assert response.status_code == 404
    assert "Page not found" in response.text


# ---------------------------------------------------------------------------
# 7.2 · duplicate is shallow and starts as a draft
# ---------------------------------------------------------------------------


def test_duplicate_creates_a_second_binding_as_a_draft(client, campaign_store):
    source = deepcopy(campaign_store._row("volunteers-2026"))
    response = client.post(
        "/campaigns/volunteers-2026/duplicate", follow_redirects=False
    )
    assert response.status_code == 303
    assert "duplicated=1" in response.headers["location"]

    copy = campaign_store._row("volunteers-2026-copy")
    assert copy["slug"].endswith("-copy")
    assert copy["list_id"] == source["list_id"]
    assert copy["template_id"] == source["template_id"]
    assert copy["status"] == "draft"
    assert campaign_store._row("volunteers-2026") == source


# ---------------------------------------------------------------------------
# 7.3 · rename changes only the name
# ---------------------------------------------------------------------------


def test_rename_changes_only_the_name(client, campaign_store):
    page = client.get("/volunteers/campaigns/volunteers-2026/rename")
    assert page.status_code == 200
    assert 'name="name" value="2026 volunteers"' in page.text

    response = client.post(
        "/campaigns/volunteers-2026/rename",
        data={"name": "Volunteers 2026"},
        follow_redirects=False,
    )
    assert response.status_code == 303

    row = campaign_store._row("volunteers-2026")
    assert row["name"] == "Volunteers 2026"
    assert row["list_id"] == "list-volunteers-2026"
    assert row["list_name"] == "2026 volunteers"
    assert row["template_id"] == "tpl-volunteer-info"
    assert row["template_name"] == "Volunteer info & schedule"
    references = campaign_store.references("volunteers-2026")
    assert references["list"]["name"] == "2026 volunteers"
    assert references["template"]["name"] == "Volunteer info & schedule"


# ---------------------------------------------------------------------------
# 7.4 · delete needs confirmation and keeps the binding
# ---------------------------------------------------------------------------


def test_delete_without_confirmation_returns_409_and_deletes_nothing(
    client, campaign_store
):
    response = client.post(
        "/campaigns/volunteers-2026/delete", follow_redirects=False
    )
    assert response.status_code == 409
    assert "Not deleted" in response.text
    assert campaign_store._row("volunteers-2026")["slug"] == "volunteers-2026"
    assert len(campaign_store.sends["volunteers-2026"]) == 2


def test_delete_with_confirmation_removes_the_campaign_and_its_sends(
    client, campaign_store
):
    copy_slug = campaign_store.duplicate("volunteers-2026")
    campaign_store.sends[copy_slug] = ["queued"]
    response = client.post(
        f"/campaigns/{copy_slug}/delete?confirm=1", follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"].startswith("/volunteers/campaigns?deleted=1")

    with pytest.raises(CampaignError):
        campaign_store._row(copy_slug)
    assert copy_slug not in campaign_store.sends

    # The original and its list/template binding survive untouched.
    original = campaign_store._row("volunteers-2026")
    assert original["list_id"] == "list-volunteers-2026"
    assert original["template_id"] == "tpl-volunteer-info"
    references = campaign_store.references("volunteers-2026")
    assert references["list"]["name"] == "2026 volunteers"
    assert references["template"]["name"] == "Volunteer info & schedule"
    assert len(campaign_store.sends["volunteers-2026"]) == 2


# ---------------------------------------------------------------------------
# 7.5 · the delete confirmation states the counts and the survivors
# ---------------------------------------------------------------------------


def test_delete_confirmation_page_states_counts_and_survivors(client):
    body = client.get("/volunteers/campaigns/volunteers-2026/delete").text
    assert "1 campaign, 2 send records." in body
    assert "Keeps the list (128 people) and the template." in body
    assert "2026 volunteers" in body
    assert "Volunteer info &amp; schedule" in body
    assert "/campaigns/volunteers-2026/delete?confirm=1" in body


# ---------------------------------------------------------------------------
# 7.6 · a campaign with no list or template is a deliberate draft
# ---------------------------------------------------------------------------


def test_create_without_a_list_or_template_renders_an_honest_card(
    client, campaign_store
):
    response = client.post(
        "/campaigns",
        data={"name": "Spring push", "kind": "volunteer_recruitment"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    row = campaign_store._row("spring-push")
    assert row["status"] == "draft"
    assert "list_id" not in row
    assert "template_id" not in row

    body = client.get("/volunteers/campaigns").text
    card = card_for(body, "spring-push")
    assert "no audience yet" in card
    assert "no template yet" in card


# ---------------------------------------------------------------------------
# 7.7 · a duplicate slug is a readable conflict
# ---------------------------------------------------------------------------


def test_create_with_an_existing_slug_returns_409_with_a_message(client):
    response = client.post(
        "/campaigns",
        data={"name": "Volunteers 2026", "kind": "volunteer_recruitment"},
        follow_redirects=False,
    )
    assert response.status_code == 409
    assert "already exists" in response.text
    assert "Nothing was written" in response.text


def test_create_rejects_an_unknown_kind(client):
    response = client.post(
        "/campaigns",
        data={"name": "Wrong kind", "kind": "not_a_kind"},
        follow_redirects=False,
    )
    assert response.status_code == 422
    assert "Choose a campaign kind" in response.text


# ---------------------------------------------------------------------------
# JSON-capable POSTs (the assistant screen will call the same verbs)
# ---------------------------------------------------------------------------


def test_post_verbs_answer_json(client):
    created = client.post(
        "/campaigns",
        json={"name": "API campaign", "kind": "volunteer_recruitment"},
    )
    assert created.status_code == 201
    assert created.json()["campaign"]["slug"] == "api-campaign"

    duplicated = client.post(
        "/campaigns/api-campaign/duplicate", headers={"accept": "application/json"}
    )
    assert duplicated.status_code == 201
    assert duplicated.json()["slug"] == "api-campaign-copy"

    renamed = client.post(
        "/campaigns/api-campaign/rename",
        json={"name": "API campaign renamed"},
        headers={"accept": "application/json"},
    )
    assert renamed.status_code == 200
    assert renamed.json()["campaign"]["name"] == "API campaign renamed"

    refused = client.post(
        "/campaigns/api-campaign/delete", headers={"accept": "application/json"}
    )
    assert refused.status_code == 409
    assert refused.json()["code"] == "confirmation_required"

    deleted = client.post(
        "/campaigns/api-campaign/delete?confirm=1",
        headers={"accept": "application/json"},
    )
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True


# ---------------------------------------------------------------------------
# Repository verbs, against in-memory collections
# ---------------------------------------------------------------------------


def _dig(document: Any, path: str) -> Any:
    current = document
    for part in path.split("."):
        if not isinstance(current, dict):
            return None
        current = current.get(part)
    return current


def _matches(document: dict[str, Any], query: dict[str, Any]) -> bool:
    for key, expected in query.items():
        if key == "$or":
            return any(_matches(document, clause) for clause in expected)
        actual = _dig(document, key)
        if isinstance(expected, dict):
            if "$in" in expected and actual not in expected["$in"]:
                return False
            if "$nin" in expected and actual in expected["$nin"]:
                return False
            if "$ne" in expected and actual == expected["$ne"]:
                return False
            if "$exists" in expected and (actual is not None) != expected["$exists"]:
                return False
            if "$all" in expected and not all(
                item in (actual or []) for item in expected["$all"]
            ):
                return False
        elif actual != expected:
            return False
    return True


class FakeCursor:
    def __init__(self, documents: list[dict[str, Any]]) -> None:
        self.documents = documents

    def sort(self, spec: list[tuple[str, int]]) -> "FakeCursor":
        for key, direction in reversed(spec):
            self.documents.sort(
                key=lambda row: (row.get(key) is None, row.get(key)),
                reverse=direction < 0,
            )
        return self

    def limit(self, count: int) -> "FakeCursor":
        self.documents = self.documents[:count]
        return self

    def __iter__(self):
        return iter(self.documents)


class FakeCollection:
    """Only the collection operations the campaign verbs call."""

    def __init__(self, documents: Optional[list[dict[str, Any]]] = None) -> None:
        self.documents = [deepcopy(document) for document in documents or []]

    def find_one(
        self, query: Optional[dict[str, Any]] = None, projection: Any = None
    ) -> Optional[dict[str, Any]]:
        for document in self.documents:
            if _matches(document, query or {}):
                return document
        return None

    def find(self, query: Optional[dict[str, Any]] = None, projection: Any = None):
        return FakeCursor(
            [dict(document) for document in self.documents if _matches(document, query or {})]
        )

    def insert_one(self, document: dict[str, Any]) -> SimpleNamespace:
        stored = deepcopy(document)
        stored.setdefault("_id", ObjectId())
        self.documents.append(stored)
        return SimpleNamespace(inserted_id=stored["_id"])

    def update_one(
        self,
        query: dict[str, Any],
        update: dict[str, Any],
        upsert: bool = False,
    ) -> SimpleNamespace:
        for document in self.documents:
            if _matches(document, query):
                for key, value in update.get("$set", {}).items():
                    document[key] = value
                return SimpleNamespace(matched_count=1, upserted_id=None)
        if upsert:
            stored = dict(query)
            stored.update(update.get("$set", {}))
            stored.update(update.get("$setOnInsert", {}))
            stored.setdefault("_id", ObjectId())
            self.documents.append(stored)
            return SimpleNamespace(matched_count=0, upserted_id=stored["_id"])
        return SimpleNamespace(matched_count=0, upserted_id=None)

    def delete_one(self, query: dict[str, Any]) -> SimpleNamespace:
        for index, document in enumerate(self.documents):
            if _matches(document, query):
                del self.documents[index]
                return SimpleNamespace(deleted_count=1)
        return SimpleNamespace(deleted_count=0)

    def delete_many(self, query: dict[str, Any]) -> SimpleNamespace:
        before = len(self.documents)
        self.documents = [
            document for document in self.documents if not _matches(document, query)
        ]
        return SimpleNamespace(deleted_count=before - len(self.documents))

    def count_documents(self, query: dict[str, Any]) -> int:
        return sum(1 for document in self.documents if _matches(document, query))

    def aggregate(self, pipeline: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return []


NOW = datetime(2026, 1, 12, 8, 0, tzinfo=timezone.utc)


def seed_campaign(**overrides: Any) -> dict[str, Any]:
    document = {
        "slug": "volunteers-2026",
        "name": "2026 volunteers",
        "kind": "volunteer_recruitment",
        "status": "draft",
        "year": 2026,
        "list_id": "list-volunteers-2026",
        "list_name": "2026 volunteers",
        "template_id": "tpl-volunteer-info",
        "template_name": "Volunteer info & schedule",
        "created_at": NOW,
        "updated_at": NOW,
        "schema_version": 1,
    }
    document.update(overrides)
    return document


@pytest.fixture()
def repo_collections(monkeypatch):
    campaigns_coll = FakeCollection()
    outreach_coll = FakeCollection()
    runs_coll = FakeCollection()
    monkeypatch.setattr(campaigns_repo, "_coll", lambda: campaigns_coll)
    monkeypatch.setattr(outreach_repo, "_coll", lambda: outreach_coll)
    monkeypatch.setattr(runs_repo, "_coll", lambda: runs_coll)
    monkeypatch.setattr(people_repo, "_coll", lambda: FakeCollection())
    monkeypatch.setattr(orgs_repo, "_coll", lambda: FakeCollection())
    return SimpleNamespace(
        campaigns=campaigns_coll, outreach=outreach_coll, runs=runs_coll
    )


def test_create_campaign_returns_a_draft(repo_collections):
    row = campaigns_repo.create_campaign(
        {"name": "Test", "kind": "volunteer_recruitment"}
    )
    assert row["slug"] == "test"
    assert row["status"] == "draft"
    assert row["year"] == datetime.now(timezone.utc).year


def test_create_campaign_conflicts_on_a_duplicate_slug(repo_collections):
    repo_collections.campaigns.insert_one(seed_campaign())
    with pytest.raises(CampaignError) as raised:
        campaigns_repo.create_campaign(
            {"name": "Volunteers 2026", "kind": "volunteer_recruitment"}
        )
    assert raised.value.code == "duplicate_slug"
    assert raised.value.http_status == 409
    assert "already exists" in str(raised.value)


def test_duplicate_campaign_is_a_shallow_binding(repo_collections):
    repo_collections.campaigns.insert_one(seed_campaign())
    original = deepcopy(repo_collections.campaigns.documents[0])

    new_slug = campaigns_repo.duplicate_campaign("volunteers-2026")
    assert new_slug == "volunteers-2026-copy"

    copy = campaigns_repo.get_campaign(new_slug)
    assert copy is not None
    assert copy["list_id"] == original["list_id"]
    assert copy["template_id"] == original["template_id"]
    assert copy["status"] == "draft"
    assert campaigns_repo.get_campaign("volunteers-2026") == original


def test_duplicate_campaign_suffixes_a_taken_copy_slug(repo_collections):
    repo_collections.campaigns.insert_one(seed_campaign())
    first = campaigns_repo.duplicate_campaign("volunteers-2026")
    second = campaigns_repo.duplicate_campaign("volunteers-2026")
    assert first == "volunteers-2026-copy"
    assert second == "volunteers-2026-copy-2"


def test_rename_campaign_changes_only_the_name(repo_collections):
    repo_collections.campaigns.insert_one(seed_campaign())
    updated = campaigns_repo.rename_campaign("volunteers-2026", "Volunteers 2026")
    assert updated["name"] == "Volunteers 2026"
    assert updated["list_id"] == "list-volunteers-2026"
    assert updated["list_name"] == "2026 volunteers"
    assert updated["template_id"] == "tpl-volunteer-info"
    assert updated["template_name"] == "Volunteer info & schedule"

    with pytest.raises(CampaignError) as raised:
        campaigns_repo.rename_campaign("volunteers-2026", "   ")
    assert raised.value.code == "invalid_name"
    assert raised.value.http_status == 422


def test_delete_campaign_removes_its_sends_and_keeps_the_neighbour(repo_collections):
    repo_collections.campaigns.insert_one(seed_campaign())
    repo_collections.campaigns.insert_one(
        seed_campaign(slug="alumni-2026", name="2026 alumni")
    )
    repo_collections.outreach.documents.extend(
        [
            {"campaign_slug": "volunteers-2026", "status": "sent"},
            {"campaign_slug": "volunteers-2026", "status": "queued"},
            {"campaign_slug": "alumni-2026", "status": "sent"},
        ]
    )

    result = campaigns_repo.delete_campaign("volunteers-2026", confirm=True)
    assert result["sends"] == 2
    assert campaigns_repo.get_campaign("volunteers-2026") is None
    assert campaigns_repo.get_campaign("alumni-2026") is not None
    assert [row["campaign_slug"] for row in repo_collections.outreach.documents] == [
        "alumni-2026"
    ]


def test_delete_campaign_refuses_without_confirmation(repo_collections):
    repo_collections.campaigns.insert_one(seed_campaign())
    with pytest.raises(CampaignError) as raised:
        campaigns_repo.delete_campaign("volunteers-2026")
    assert raised.value.code == "confirmation_required"
    assert raised.value.http_status == 409
    assert campaigns_repo.get_campaign("volunteers-2026") is not None
    assert repo_collections.runs.documents == []


def test_campaign_references_names_the_binding_and_counts_sends(repo_collections):
    repo_collections.campaigns.insert_one(seed_campaign())
    repo_collections.outreach.documents.extend(
        [
            {"campaign_slug": "volunteers-2026", "status": "sent"},
            {"campaign_slug": "volunteers-2026", "status": "delivered"},
            {"campaign_slug": "volunteers-2026", "status": "queued"},
        ]
    )
    references = campaigns_repo.campaign_references("volunteers-2026")
    assert references["sends"] == 3
    assert references["list"]["name"] == "2026 volunteers"
    assert references["list"]["has"] is True
    assert references["template"]["name"] == "Volunteer info & schedule"
    assert references["template"]["has"] is True


def test_every_verb_writes_exactly_one_run(repo_collections):
    repo_collections.campaigns.insert_one(seed_campaign())

    campaigns_repo.create_campaign(
        {"slug": "fresh", "name": "Fresh", "kind": "volunteer_recruitment"}
    )
    campaigns_repo.rename_campaign("fresh", "Fresh renamed")
    campaigns_repo.duplicate_campaign("fresh")
    campaigns_repo.delete_campaign("fresh-copy", confirm=True)

    rows = repo_collections.runs.documents
    assert [row["kind"] for row in rows] == [
        "campaign.create",
        "campaign.rename",
        "campaign.duplicate",
        "campaign.delete",
    ]
    assert all(row["params"]["by"] == "local" for row in rows)
    assert [row["params"]["slug"] for row in rows] == [
        "fresh",
        "fresh",
        "fresh-copy",
        "fresh-copy",
    ]
    assert all(row["status"] == "ok" for row in rows)
    assert all(row["finished_at"] is not None for row in rows)
