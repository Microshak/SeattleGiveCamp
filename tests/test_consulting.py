"""PRD 28 consulting merge semantics (live sgc_test)."""

from __future__ import annotations

from Consulting.normalize import push_to_mongo
from sgc.repo import organizations


def test_push_never_blanks_verified_email_or_duplicates_notes(test_db):
    org_id = organizations.upsert_org(
        "consulting_firm",
        "Acme Consulting",
        domain="acme.test",
        city="Seattle, WA",
        emails=[{"address": "verified@acme.test", "status": "verified-published"}],
        attributes={"email_status": "verified-published", "source": "clutch.co"},
    )
    merged = [
        {
            "company": "Acme Consulting",
            "website": "https://acme.test",
            "source": "clutch.co",
            "services": "web-developers/seattle",
            "clutch_url": "",
            "dnb_url": "",
            "company_size": "",
            "email": "",
            "email_status": "unverified",
            "notes": "from import",
        }
    ]
    push_to_mongo(merged)
    push_to_mongo(merged)
    doc = organizations.get_org(org_id)
    assert doc["emails"][0]["status"] == "verified-published"
    assert (doc["attributes"] or {}).get("email_status") == "verified-published"
    notes = [note for note in doc.get("notes", []) if "from import" in note.get("text", "")]
    assert len(notes) == 1
