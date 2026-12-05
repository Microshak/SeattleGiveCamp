"""PRD 29 venue merge/preservation tests (live sgc_test)."""

from __future__ import annotations

import csv
from pathlib import Path

from sgc.db import get_db
from sgc.repo import organizations
from Venues import venue_contacts


def _seed_venue():
    org_id = organizations.upsert_org(
        "venue",
        "The Hall",
        city="Seattle",
        phones=[{"e164": "+12065550100", "raw": "(206) 555-0100", "status": "new", "source": "regex"}],
        emails=[{"address": "hall@example.test", "status": "unverified", "source": "import"}],
        attributes={"venue": {"category": "hall", "priority": 1}, "discovery": {"status": "found"}},
    )
    organizations.set_pipeline(org_id, stage="contacted", priority=1)
    db = get_db()
    db.organizations.update_one({"_id": org_id}, {"$set": {"phones.0.status": "verified"}})
    organizations.add_note(org_id, "human note", "mike")
    return org_id


def _csv_from_docs(tmp_path, docs):
    path = tmp_path / "venues.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=venue_contacts.SHEET_HEADERS)
        writer.writeheader()
        writer.writerows(docs)
    return path


def test_push_preserves_human_fields(test_db, tmp_path, monkeypatch):
    org_id = _seed_venue()
    doc = organizations.get_org(org_id)
    path = _csv_from_docs(tmp_path, [venue_contacts._registry_row(doc)])
    monkeypatch.setattr(venue_contacts, "REGISTRY", path)
    venue_contacts.step_push(apply=True)
    org = organizations.get_org(org_id)
    assert org["pipeline"]["stage"] == "contacted"
    assert org["phones"][0]["status"] == "verified"
    assert any(note.get("text") == "human note" for note in org.get("notes", []))
    assert org["phones"][0]["source"] == "regex"


def test_push_twice_and_missing_row_is_untouched(test_db, tmp_path, monkeypatch):
    org_id = _seed_venue()
    doc = organizations.get_org(org_id)
    path = _csv_from_docs(tmp_path, [venue_contacts._registry_row(doc)])
    monkeypatch.setattr(venue_contacts, "REGISTRY", path)
    venue_contacts.step_push(apply=True)
    venue_contacts.step_push(apply=True)
    assert get_db()["organizations"].count_documents({"kind": "venue"}) == 1
    empty = _csv_from_docs(tmp_path, [])
    monkeypatch.setattr(venue_contacts, "REGISTRY", empty)
    venue_contacts.step_push(apply=True)
    assert organizations.get_org(org_id) is not None


def test_registry_and_source_rows_keep_primary_counts(test_db):
    org_id = _seed_venue()
    doc = organizations.get_org(org_id)
    registry = venue_contacts._registry_row(doc)
    assert registry["Name"] == "The Hall"
    assert registry["phone"] == "+12065550100"
    assert registry["Email"] == "hall@example.test"
    assert registry["call_status"] == "contacted"
    source = venue_contacts._source_row(doc)
    assert source["Name"] == "The Hall"
