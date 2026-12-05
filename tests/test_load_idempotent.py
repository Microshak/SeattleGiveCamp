"""Live idempotency + verification tests against ``sgc_test``."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from sgc.schema import COLLECTIONS
from tools import manifest
from tools import migrate_sheets


def _snapshot() -> dict:
    tabs = {}
    for spec in manifest.TABS:
        tabs[spec.key] = {
            "sheet_id": spec.sheet_id,
            "sheet": spec.sheet,
            "tab": spec.tab,
            "header": [],
            "rows": [],
            "header_mode": spec.header_mode,
        }
    charity_header = [
        "CharityId", "Name", "Status", "EntityWebsite", "FederalTaxExemptText", "Email",
        "Purpose", "EntityPhoneNumber", "LegalFullAddress", "LegalStreetAddress", "LegalCity",
        "LegalState", "LegalZip5", "EntityFullAddress", "EntityStreetAddress", "EntityCity",
        "EntityState", "EntityZip5", "MailingFullAddress", "MailingStreetAddress",
        "MailingCity", "MailingState", "MailingZip5",
    ]
    tabs["charities/Filtered Charities"] = {
        **tabs["charities/Filtered Charities"],
        "header": charity_header,
        "rows": [
            ["1", "One", "Active", "", "501(c)(3)", "one@example.test", "", "", "", "", "",
             "", "", "", "", "", "", "", "", "", "", "", ""],
            ["2", "Two", "Active", "", "501(c)(3)", "two@example.test", "", "", "", "", "",
             "", "", "", "", "", "", "", "", "", "", "", ""],
        ],
    }
    tabs["sponsors/Companies"] = {
        **tabs["sponsors/Companies"],
        "rows": [["http://acme.test", "Acme"], ["http://acme.test/about", ""]],
    }
    venue_header = [
        "Name", "category", "address", "city", "website", "phone", "phone_raw", "phone_alt",
        "phone_label", "department", "contact_name", "contact_title", "Email", "email_alt",
        "email_status", "phone_status", "priority", "best_time", "call_status", "call_outcome",
        "call_date", "send_status", "tracked_link", "source_url", "notes",
    ]
    tabs["charities/Venues"] = {
        **tabs["charities/Venues"],
        "header": venue_header,
        "rows": [["The Hall", "venue", "", "Seattle", "https://hall.test", "+12065550100",
                  "", "", "Main", "", "", "", "hi@hall.test", "", "mx-candidate", "verified",
                  "1", "", "new", "", "", "", "", "", ""]],
    }
    source_header = [
        "Name", "website", "category", "city", "priority", "notes", "status", "found", "phone",
        "email", "last_run", "source_url", "url_status", "url_source", "url_candidates",
    ]
    tabs["charities/Venue Sources"] = {
        **tabs["charities/Venue Sources"],
        "header": source_header,
        "rows": [["The Hall", "https://hall.test", "venue", "Seattle", "1", "", "found",
                  "phone+email", "+12065550100", "hi@hall.test", "", "", "", "", ""]],
    }
    channel_header = [
        "channel_id", "channel_name", "platform", "target_url", "tracked_link", "copy",
        "status", "posted_at", "notes", "clicks_signups",
    ]
    tabs["channels/Volunteer Channels"] = {
        **tabs["channels/Volunteer Channels"],
        "header": channel_header,
        "rows": [["reddit-a", "r/A", "reddit", "https://reddit.test/a", "", "hello",
                  "drafted", "", "", "0"]],
    }
    tabs["alumni/Alumn"] = {
        **tabs["alumni/Alumn"],
        "header": ["Name", "Email"],
        "rows": [["Ada", "ada@example.test"]],
    }
    return {"tabs": tabs}


def _write_snapshot(path: Path, snapshot: dict) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    entries = []
    for key, payload in snapshot["tabs"].items():
        filename = key.replace("/", "__") + ".jsonl"
        (path / filename).write_text(json.dumps(payload) + "\n", encoding="utf-8")
        entries.append(
            {
                "sheet": payload["sheet"],
                "tab": payload["tab"],
                "jsonl": filename,
                "rows": len(payload["rows"]),
                "skip": None,
            }
        )
    (path / "manifest.json").write_text(
        json.dumps({"snapshot": path.name, "tabs": entries}), encoding="utf-8"
    )
    return path


def _content_hash(db) -> str:
    digest = hashlib.sha256()
    for name in COLLECTIONS:
        if name == "runs":
            continue
        docs = []
        for doc in db[name].find().sort("_id", 1):
            doc.pop("created_at", None)
            doc.pop("updated_at", None)
            doc.pop("_id", None)
            docs.append(doc)
        digest.update(name.encode())
        digest.update(json.dumps(docs, sort_keys=True, default=str).encode())
    return digest.hexdigest()


def test_load_twice_is_idempotent(test_db):
    snapshot = _snapshot()
    first = migrate_sheets.apply_load(snapshot)
    counts_first = {name: test_db[name].count_documents({}) for name in COLLECTIONS}
    hash_first = _content_hash(test_db)
    second = migrate_sheets.apply_load(snapshot)
    counts_second = {name: test_db[name].count_documents({}) for name in COLLECTIONS}
    hash_second = _content_hash(test_db)
    assert first["written"] == second["written"]
    assert counts_first == counts_second
    assert hash_first == hash_second
    assert counts_first["organizations"] == 4  # 2 charities + 1 venue + 1 sponsor
    assert counts_first["people"] == 1
    assert counts_first["channels"] == 1


def test_verify_pass_then_fail_on_missing_provenance(test_db, tmp_path, monkeypatch):
    snapshot = _snapshot()
    migrate_sheets.apply_load(snapshot)
    snapshot_dir = _write_snapshot(tmp_path / "snap", snapshot)
    monkeypatch.setattr(migrate_sheets, "REPO_ROOT", tmp_path)

    report = tmp_path / "report"
    args = argparse.Namespace(out=str(report), snapshot=str(snapshot_dir))
    assert migrate_sheets.cmd_verify(args) == 0

    # An orphan ledger row is a warning, not a failure.
    test_db["outreach"].insert_one(
        {
            "event_key": "orphan-1",
            "campaign_slug": "alumni-2026",
            "channel": "email",
            "status": "sent",
            "recipient": {"email": "orphan@example.test", "email_normalized": "orphan@example.test"},
            "created_at": migrate_sheets.utcnow(),
            "updated_at": migrate_sheets.utcnow(),
            "schema_version": 1,
        }
    )
    assert migrate_sheets.cmd_verify(argparse.Namespace(out=str(report), snapshot=str(snapshot_dir))) == 0

    # Removing a provenance entry must fail the gate.
    org = test_db["organizations"].find_one({"attributes.charity_id": "1"})
    test_db["organizations"].update_one({"_id": org["_id"]}, {"$pop": {"legacy": 1}})
    assert migrate_sheets.cmd_verify(argparse.Namespace(out=str(report), snapshot=str(snapshot_dir))) == 1
