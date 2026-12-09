"""Pure transform tests for the awkward tabs.

All addresses are fake; no PII is checked in.
"""

from __future__ import annotations

import pytest

from tools import manifest, transforms
from tools.migrate_sheets import _group_records, _merge_groups


def snapshot(key: str, header, rows):
    spec = manifest.TAB_BY_KEY[key]
    return {
        "sheet_id": spec.sheet_id,
        "sheet": spec.sheet,
        "tab": spec.tab,
        "header": list(header),
        "rows": [list(row) for row in rows],
        "header_mode": spec.header_mode,
    }


def test_headerless_companies_uses_website_name_and_rejects_non_urls():
    spec = manifest.TAB_BY_KEY["sponsors/Companies"]
    records = transforms.sponsor_companies(
        snapshot(
            "sponsors/Companies",
            [],
            [
                ["http://acme.test", "Acme"],
                ["http://acme.test/about", ""],
                ["not a url", "Bad"],
            ],
        ),
        spec,
    )
    assert len([r for r in records if r["entity"] == "organizations"]) == 2
    assert len([r for r in records if r["entity"] == "rejected"]) == 1
    docs = [r["doc"] for r in records if r["entity"] == "organizations"]
    assert docs[0]["name"] == "Acme"
    assert docs[1]["name"] == "acme.test"
    assert docs[1]["tags"] == ["name-from-domain"]


def test_mixed_tracking_routes_email_url_and_garbage():
    spec = manifest.TAB_BY_KEY["sponsors/Tracking"]
    records = transforms.sponsors_tracking(
        snapshot(
            "sponsors/Tracking",
            ["Name", "Who", "Email"],
            [
                ["Acme", "Mike", "person@acme.test"],
                ["Beta", "Mike", "https://beta.test/apply/?utm_source=x"],
                ["Gamma", "Mike", "nonsense"],
            ],
        ),
        spec,
    )
    entities = [r["entity"] for r in records]
    assert entities.count("outreach") == 1
    assert entities.count("forms") == 1
    assert entities.count("rejected") == 1
    form = next(r for r in records if r["entity"] == "forms")
    assert form["doc"]["url_normalized"] == "https://beta.test/apply"


def test_venues_and_sources_merge_into_one_doc():
    source_spec = manifest.TAB_BY_KEY["charities/Venue Sources"]
    venue_spec = manifest.TAB_BY_KEY["charities/Venues"]
    sources = transforms.venue_sources(
        snapshot(
            "charities/Venue Sources",
            [
                "Name",
                "website",
                "category",
                "city",
                "priority",
                "notes",
                "status",
                "found",
                "phone",
                "email",
                "last_run",
                "source_url",
                "url_status",
                "url_source",
                "url_candidates",
            ],
            [["The Hall", "https://hall.test", "venue", "Seattle", "1", "", "found",
              "phone+email", "+12065550100", "hello@hall.test", "", "", "", "", ""]],
        ),
        source_spec,
    )
    venues = transforms.venues(
        snapshot(
            "charities/Venues",
            [
                "Name", "category", "address", "city", "website", "phone", "phone_raw",
                "phone_alt", "phone_label", "department", "contact_name", "contact_title",
                "Email", "email_alt", "email_status", "phone_status", "priority", "best_time",
                "call_status", "call_outcome", "call_date", "send_status", "tracked_link",
                "source_url", "notes",
            ],
            [["The Hall", "venue", "", "Seattle", "https://hall.test", "+12065550100",
              "(206) 555-0100", "", "Main", "", "", "", "hello@hall.test", "",
              "verified-published", "verified", "1", "", "new", "", "", "", "", "", ""]],
        ),
        venue_spec,
    )
    groups, rejected = _group_records(sources + venues)
    assert not rejected
    merged, duplicates = _merge_groups(groups)
    assert len(merged) == 1
    doc = merged[0]["doc"]
    assert doc["kind"] == "venue"
    assert len(doc["emails"]) == 1
    assert doc["emails"][0]["status"] == "verified-published"
    assert len(doc["phones"]) == 1
    assert doc["phones"][0]["status"] == "verified"
    assert len(doc["legacy"]) == 2
    assert duplicates and duplicates[0]["rows"] == 2


def test_people_merge_shares_email_and_unions_roles():
    spec = manifest.TAB_BY_KEY["alumni/Alumn"]
    records = transforms.people_alumn(
        snapshot("alumni/Alumn", ["Name", "Email"],
                 [["Ada", "ada@example.test"], ["Ada L", "ADA@example.test"]]),
        spec,
    )
    groups, _ = _group_records(records)
    merged, duplicates = _merge_groups(groups)
    assert len(merged) == 1
    doc = merged[0]["doc"]
    assert doc["name"]["full"] == "Ada"
    assert doc["dedupe_key"] == "ada|ada@example.test"
    assert len(doc["legacy"]) == 2
    assert duplicates[0]["rows"] == 2


def test_channel_priority_status_and_signup_int():
    spec = manifest.TAB_BY_KEY["channels/Volunteer Channels"]
    header = ["channel_id", "channel_name", "platform", "target_url", "tracked_link",
              "copy", "status", "posted_at", "notes", "clicks_signups"]
    rows = [
        ["reddit-a", "r/A", "reddit", "https://reddit.test/a", "", "hello", "drafted", "", "", "0"],
        ["meetup-b", "Meetup B", "meetup", "https://meetup.test/b", "", "hi", "posted",
         "2026-09-07T05:36:59.435035+00:00", "", ""],
    ]
    records = transforms.volunteer_channels(snapshot("channels/Volunteer Channels", header, rows), spec)
    docs = [r["doc"] for r in records]
    assert [d["priority"] for d in docs] == [1, 2]
    assert docs[0]["metrics"]["signups"] == 0
    assert docs[1]["posted_at"] is not None
    assert docs[1]["status"] == "posted"


def test_venue_phone_status_vocabulary():
    spec = manifest.TAB_BY_KEY["charities/Venues"]
    header = ["Name", "category", "address", "city", "website", "phone", "phone_raw",
              "phone_alt", "phone_label", "department", "contact_name", "contact_title",
              "Email", "email_alt", "email_status", "phone_status", "priority", "best_time",
              "call_status", "call_outcome", "call_date", "send_status", "tracked_link",
              "source_url", "notes"]
    rows = [["A", "", "", "Seattle", "", "+12065550100", "", "", "", "", "", "", "", "",
             "", "search-snippet", "1", "", "new", "", "", "", "", "", ""]]
    records = transforms.venues(snapshot("charities/Venues", header, rows), spec)
    phone = records[0]["doc"]["phones"][0]
    assert phone["source"] == "search-snippet"
    assert phone["status"] == "new"


def test_nonprofit_duplicate_email_tag():
    spec = manifest.TAB_BY_KEY["charities/Filtered Charities"]
    header = ["CharityId", "Name", "Status", "EntityWebsite", "FederalTaxExemptText",
              "Email", "Purpose", "EntityPhoneNumber", "LegalFullAddress", "LegalStreetAddress",
              "LegalCity", "LegalState", "LegalZip5", "EntityFullAddress", "EntityStreetAddress",
              "EntityCity", "EntityState", "EntityZip5", "MailingFullAddress",
              "MailingStreetAddress", "MailingCity", "MailingState", "MailingZip5"]
    rows = [
        ["1", "One", "Active", "", "501(c)(3)", "info@example.test", "", "", "", "", "", "", "",
         "", "", "", "", "", "", "", "", "", ""],
        ["2", "Two", "Active", "", "501(c)(3)", "INFO@example.test", "", "", "", "", "", "", "",
         "", "", "", "", "", "", "", "", "", ""],
    ]
    records = transforms.filter_charities(snapshot("charities/Filtered Charities", header, rows), spec)
    docs = [r["doc"] for r in records if r["entity"] == "organizations"]
    assert all("duplicate-email" in doc["tags"] for doc in docs)
    assert {doc["dedupe_key"] for doc in docs} == {"nonprofit|charity:1", "nonprofit|charity:2"}


def test_duplicate_form_urls_raise():
    spec = manifest.TAB_BY_KEY["sponsors/Forms"]
    rows = [["A", "https://x.test/f/"], ["B", "https://x.test/f"]]
    with pytest.raises(ValueError):
        transforms.forms(snapshot("sponsors/Forms", ["Company", "URL"], rows), spec)


def test_settings_seeds_copy_existing_values():
    from pathlib import Path

    seeds = transforms.settings_seeds(Path(__file__).resolve().parents[1])
    assert seeds["utm"]["signup_url"] == "https://givebutter.com/WlAKAi"
    assert "lutheran" in seeds["filters"]["stop_words"]
    # facts.yaml is the single source now (PRD 41/55); the old profile said 2026.
    assert seeds["event"]["year"] == 2027
    assert seeds["event"].get("venue") is None
