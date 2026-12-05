"""Repository behaviour against ``sgc_test``."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from sgc.repo import (
    campaigns,
    channels,
    forms,
    organizations,
    outreach,
    people,
    runs,
    settings,
    suppressions,
)


def test_upsert_org_is_idempotent_and_merges(test_db):
    first = organizations.upsert_org(
        "consulting_firm",
        "Acme Consulting",
        domain="https://www.acme.com/about",
        emails=["a@acme.com"],
        legacy=[{"sheet_id": "s1", "tab": "Consulting Companies", "row": 2, "key": "1"}],
    )
    second = organizations.upsert_org(
        "consulting_firm",
        "Acme Consulting Inc",
        domain="acme.com",
        emails=["b@acme.com"],
        legacy=[{"sheet_id": "s1", "tab": "Consulting Companies", "row": 2, "key": "1"}],
    )
    assert first == second
    doc = organizations.get_org(first)
    assert doc["name"] == "Acme Consulting"
    assert {e["address_normalized"] for e in doc["emails"]} == {"a@acme.com", "b@acme.com"}
    assert len(doc["legacy"]) == 1


def test_log_event_dedupes_by_event_key(test_db):
    doc = {
        "event_key": "legacy|alumni-2026|email|a@b.com",
        "campaign_slug": "alumni-2026",
        "channel": "email",
        "status": "sent",
        "recipient": {"email": "A@B.com", "email_normalized": "a@b.com"},
    }
    first = outreach.log_event(dict(doc))
    second = outreach.log_event(dict(doc))
    assert first == second
    assert test_db["outreach"].count_documents({"event_key": doc["event_key"]}) == 1


def test_contacted_emails_unions_suppressions(test_db):
    outreach.log_event(
        {
            "event_key": "sent-1",
            "campaign_slug": "nonprofits-2026",
            "channel": "email",
            "status": "sent",
            "recipient": {"email": "sent@example.com", "email_normalized": "sent@example.com"},
        }
    )
    suppressions.suppress("blocked@example.com", "hard_bounce", source="test")
    contacted = outreach.contacted_emails("nonprofits-2026")
    assert "sent@example.com" in contacted
    assert "blocked@example.com" in contacted
    assert outreach.already_contacted("nonprofits-2026", "BLOCKED@example.com")


def test_suppression_lifecycle(test_db):
    suppressions.suppress("bad@example.com", "hard_bounce", detail="550")
    assert suppressions.is_suppressed("BAD@example.com")
    assert "bad@example.com" in suppressions.active_emails()
    assert suppressions.unsuppress("bad@example.com")
    assert not suppressions.is_suppressed("bad@example.com")


def test_next_channel_order_and_claim(test_db):
    base = {
        "campaign_slug": "volunteer-channels-2026",
        "platform": "meetup",
        "copy": {"text": "hello"},
        "status": "drafted",
    }
    channels.upsert_seed({**base, "channel_id": "second", "name": "Second", "priority": 2})
    channels.upsert_seed({**base, "channel_id": "first", "name": "First", "priority": 1})
    assert channels.next_channel("volunteer-channels-2026", "meetup")["channel_id"] == "first"
    claimed = channels.claim_next("volunteer-channels-2026", "meetup")
    assert claimed["channel_id"] == "first"
    assert channels.next_channel("volunteer-channels-2026", "meetup")["channel_id"] == "second"


def test_forms_flow(test_db):
    forms.add_form("Acme", "http://x.com/f/?utm_source=a")
    pending = forms.next_pending()
    assert len(pending) == 1
    key = pending[0]["url_normalized"]
    assert forms.mark_submitted(key)
    assert forms.is_submitted("https://x.com/f")
    assert forms.next_pending() == []


def test_runs_and_settings(test_db):
    run_id = runs.start_run("sheet_import", {"limit": 1})
    runs.finish_run(run_id, "ok", {"read": 1})
    assert runs.last_run("sheet_import")["status"] == "ok"
    settings.set_setting("filters", {"stop_words": ["pta"]})
    assert settings.get_setting("filters") == {"stop_words": ["pta"]}


def test_people_merge_by_email(test_db):
    first = people.upsert_person(
        "Ada Lovelace", emails=["ada@example.com"], roles=["alumni"]
    )
    second = people.upsert_person(
        "Ada L.", emails=["ADA@example.com"], roles=["volunteer"]
    )
    assert first == second
    doc = people.get_person(first)
    assert set(doc["roles"]) == {"alumni", "volunteer"}
    assert doc["name"]["full"] == "Ada Lovelace"


def test_campaign_upsert(test_db):
    cid = campaigns.upsert_campaign(
        {
            "slug": "alumni-2026",
            "name": "Alumni 2026",
            "kind": "volunteer_recruitment",
            "year": 2026,
            "status": "active",
        }
    )
    assert campaigns.get_campaign("alumni-2026")["_id"] == cid
    assert len(campaigns.list_campaigns("active")) == 1
