"""PRD 26 recipient selection rules (live sgc_test)."""

from __future__ import annotations

from sgc.repo import campaigns, organizations, outreach, people, settings, suppressions
from sgc.repo.outreach import pending_recipients


def _campaign(slug="nonprofits-2026", **extra):
    campaigns.upsert_campaign(
        {
            "slug": slug,
            "name": slug,
            "kind": "nonprofit_applications",
            "year": 2026,
            "status": "active",
            "audience": {"kinds": ["nonprofit"]},
            **extra,
        }
    )


def _org(name, email, **kw):
    return organizations.upsert_org("nonprofit", name, emails=[email], **kw)


def test_selection_excludes_contacted_suppressed_and_duplicates(test_db):
    _campaign()
    settings.set_setting("filters", {"stop_words": [], "filter_mode": "true"})
    kept = _org("Keep Org", "keep@example.test")
    _org("Duplicate Org", "KEEP@example.test")
    suppressed = _org("Suppressed Org", "suppressed@example.test")
    contacted = _org("Contacted Org", "contacted@example.test")
    do_not = _org("Do Not Contact", "dnc@example.test")
    organizations.set_do_not_contact(do_not, True)
    suppressions.suppress("suppressed@example.test", "hard_bounce", source="test")
    outreach.log_event(
        {
            "event_key": "sent-1",
            "campaign_slug": "nonprofits-2026",
            "channel": "email",
            "status": "sent",
            "recipient": {"email": "contacted@example.test", "email_normalized": "contacted@example.test"},
        }
    )
    selected = pending_recipients("nonprofits-2026")
    addresses = {item["email_normalized"] for item in selected}
    assert "keep@example.test" in addresses
    assert "suppressed@example.test" not in addresses
    assert "contacted@example.test" not in addresses
    assert "dnc@example.test" not in addresses
    assert len([item for item in selected if item["email_normalized"] == "keep@example.test"]) == 1


def test_stop_words_and_filter_mode_override(test_db):
    _campaign()
    _org("School Org", "school@example.test")
    _org("Good Org", "good@example.test")
    settings.set_setting("filters", {"stop_words": ["school"], "filter_mode": "true"})
    assert {item["email_normalized"] for item in pending_recipients("nonprofits-2026")} == {"good@example.test"}
    assert {
        item["email_normalized"]
        for item in pending_recipients("nonprofits-2026", filter_mode="FALSE")
    } == {"school@example.test", "good@example.test"}


def test_people_audience_and_roles(test_db):
    campaigns.upsert_campaign(
        {
            "slug": "alumni-2026",
            "name": "Alumni",
            "kind": "volunteer_recruitment",
            "year": 2026,
            "status": "active",
            "audience": {"roles": ["alumni"]},
        }
    )
    settings.set_setting("filters", {"stop_words": [], "filter_mode": "true"})
    people.upsert_person("Ada", emails=["ada@example.test"], roles=["alumni"])
    people.upsert_person("Bob", emails=["bob@example.test"], roles=["volunteer"])
    selected = pending_recipients("alumni-2026")
    assert {item["email_normalized"] for item in selected} == {"ada@example.test"}


def test_ambiguous_claims_are_excluded(test_db):
    from datetime import datetime, timedelta, timezone

    _campaign()
    settings.set_setting("filters", {"stop_words": [], "filter_mode": "true"})
    _org("Ambiguous Org", "ambiguous@example.test")
    outreach.log_event(
        {
            "event_key": "claim|nonprofits-2026|ambiguous@example.test|2026-12-01",
            "campaign_slug": "nonprofits-2026",
            "channel": "email",
            "status": "failed",
            "at": datetime.now(timezone.utc) - timedelta(days=2),
            "recipient": {"email": "ambiguous@example.test", "email_normalized": "ambiguous@example.test"},
            "meta": {"reason": "ambiguous-claim"},
        }
    )
    assert pending_recipients("nonprofits-2026") == []
