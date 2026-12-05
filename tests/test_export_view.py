"""PRD 30 read-only mirror projections (no Google API call)."""

from __future__ import annotations

from sgc.repo import campaigns, channels, forms, organizations, outreach, people
from tools.export_sheet_view import projections


def test_projections_match_collection_counts(test_db):
    campaigns.upsert_campaign(
        {"slug": "x-2026", "name": "X", "kind": "volunteer_recruitment", "year": 2026, "status": "active"}
    )
    organizations.upsert_org("nonprofit", "One", emails=["one@example.test"])
    people.upsert_person("Ada", emails=["ada@example.test"], roles=["alumni"])
    channels.upsert_seed(
        {
            "channel_id": "c1",
            "campaign_slug": "x-2026",
            "name": "C1",
            "platform": "reddit",
            "status": "drafted",
            "priority": 1,
        }
    )
    forms.add_form("Acme", "https://x.test/a")
    outreach.log_event(
        {
            "event_key": "e1",
            "campaign_slug": "x-2026",
            "channel": "email",
            "status": "sent",
            "recipient": {"email": "one@example.test", "email_normalized": "one@example.test"},
        }
    )
    rows = projections(test_db)
    assert len(rows["Organizations"]) - 1 == test_db["organizations"].count_documents({})
    assert len(rows["Outreach"]) - 1 == test_db["outreach"].count_documents({})
    assert len(rows["Channels"]) - 1 == test_db["channels"].count_documents({})
    assert len(rows["Forms"]) - 1 == test_db["forms"].count_documents({})
    assert len(rows["People"]) - 1 == test_db["people"].count_documents({})
