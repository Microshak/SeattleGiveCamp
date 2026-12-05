"""Repeatable Google Sheets → MongoDB importer (PRD 25).

Usage::

    python tools/migrate_sheets.py snapshot [--sheet KEY] [--tab NAME] [--out DIR]
    python tools/migrate_sheets.py load     [--entity ENTITY] [--apply] [--limit N] [--prune --yes]
    python tools/migrate_sheets.py verify   [--out DIR]
    python tools/migrate_sheets.py all      [--apply]

Snapshots and reports live under ``migration/`` (gitignored, contains PII).  The
sheet is never written to.
"""

from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import json
import os
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(REPO_ROOT / ".env", override=False)

from pymongo import UpdateOne  # noqa: E402
from pymongo.errors import PyMongoError  # noqa: E402

from sgc.db import get_db  # noqa: E402
from sgc.normalize import normalize_email, normalize_name  # noqa: E402
from sgc.repo import campaigns, forms as forms_repo, settings  # noqa: E402
from sgc.repo import runs  # noqa: E402
from sgc.repo._util import utcnow  # noqa: E402
from sgc.schema import COLLECTIONS, counts  # noqa: E402
from tools import manifest  # noqa: E402
from tools import transforms  # noqa: E402

DEFAULT_SERVICE_ACCOUNT = "GMailer/seattlegivecamp-1373-0bf9a18afc34.json"
MIGRATION_DIR = REPO_ROOT / "migration"
SNAPSHOT_ROOT = MIGRATION_DIR / "snapshots"
REPORT_ROOT = MIGRATION_DIR / "reports"


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%SZ")


def service_account_path() -> Path:
    raw = os.getenv("SERVICE_ACCOUNT_FILE", "").strip() or DEFAULT_SERVICE_ACCOUNT
    candidate = Path(raw)
    options = [
        candidate if candidate.is_absolute() else None,
        (REPO_ROOT / candidate) if not candidate.is_absolute() else None,
        REPO_ROOT / "GMailer" / candidate,
        REPO_ROOT / "GMailer" / candidate.name,
        Path.cwd() / candidate,
    ]
    for option in options:
        if option is not None and option.exists():
            return option.resolve()
    raise FileNotFoundError(
        f"service account file not found for SERVICE_ACCOUNT_FILE={raw!r} "
        f"(tried {REPO_ROOT / 'GMailer'})"
    )


def _gspread_client():
    import gspread

    return gspread.service_account(filename=str(service_account_path()))


def _read_tab(ws, *, attempts: int = 4) -> list[list[str]]:
    import gspread

    delay = 20
    last: Optional[Exception] = None
    for attempt in range(attempts):
        try:
            return ws.get_all_values()
        except gspread.exceptions.APIError as exc:
            last = exc
            text = str(exc)
            if "429" not in text and "Quota exceeded" not in text:
                raise
            if attempt == attempts - 1:
                break
            print(
                f"  429 quota on {ws.title!r}; sleeping {delay}s "
                f"(attempt {attempt + 1}/{attempts})",
                file=sys.stderr,
            )
            time.sleep(delay)
            delay *= 2
    raise RuntimeError(f"failed to read tab {ws.title!r} after {attempts} attempts: {last}")


def _write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        if header:
            writer.writerow(header)
        writer.writerows(rows)


def cmd_snapshot(args: argparse.Namespace) -> int:
    specs = list(manifest.TABS)
    if args.sheet:
        specs = [spec for spec in specs if spec.sheet == args.sheet]
    if args.tab:
        specs = [spec for spec in specs if spec.tab == args.tab]
    if not specs:
        print("no tabs matched the filters", file=sys.stderr)
        return 2

    out_dir = Path(args.out) if args.out else SNAPSHOT_ROOT / utc_stamp()
    out_dir.mkdir(parents=True, exist_ok=True)
    client = _gspread_client()
    opened: dict[str, Any] = {}
    index: list[dict[str, Any]] = []
    started = datetime.now(timezone.utc)

    for number, spec in enumerate(specs, start=1):
        sheet_id = manifest.SPREADSHEETS[spec.sheet]
        try:
            if sheet_id not in opened:
                opened[sheet_id] = client.open_by_key(sheet_id)
            spreadsheet = opened[sheet_id]
            ws = spreadsheet.worksheet(spec.tab)
            values = _read_tab(ws)
        except Exception as exc:
            print(f"snapshot failed on {spec.key}: {exc}", file=sys.stderr)
            return 1

        if spec.header_mode == "absent":
            header: list[str] = []
            rows = [list(row) for row in values]
        elif values:
            header = list(values[0])
            rows = [list(row) for row in values[1:]]
        else:
            header, rows = [], []

        wanted = [name for name in spec.required_headers if name]
        lowered = {name.strip().lower() for name in header}
        missing = [name for name in wanted if name.strip().lower() not in lowered]
        if spec.is_importable and spec.header_mode == "present" and missing:
            print(
                f"header mismatch on {spec.key}: missing {missing}; saw {header[:8]}",
                file=sys.stderr,
            )
            return 1

        payload = {
            "spreadsheet_title": spreadsheet.title,
            "sheet_id": sheet_id,
            "sheet": spec.sheet,
            "tab": spec.tab,
            "header_mode": spec.header_mode,
            "header": header,
            "rows": rows,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
        }
        stem = f"{spec.sheet}__{spec.tab}".replace("/", "_")
        jsonl_path = out_dir / f"{stem}.jsonl"
        csv_path = out_dir / f"{stem}.csv"
        line = json.dumps(payload, ensure_ascii=False)
        jsonl_path.write_text(line + "\n", encoding="utf-8")
        _write_csv(csv_path, header, rows)
        digest = hashlib.sha256(line.encode("utf-8")).hexdigest()
        index.append(
            {
                "spreadsheet_title": spreadsheet.title,
                "spreadsheet_id": sheet_id,
                "sheet": spec.sheet,
                "tab": spec.tab,
                "header_mode": spec.header_mode,
                "rows": len(rows),
                "skip": spec.skip,
                "jsonl": jsonl_path.name,
                "csv": csv_path.name,
                "sha256": digest,
            }
        )
        print(
            f"tab {number}/{len(specs)} {spec.key}: {len(rows)} rows"
            + (f" (skip: {spec.skip})" if spec.skip else ""),
            file=sys.stderr,
        )
        time.sleep(1)

    summary = {
        "snapshot": out_dir.name,
        "started_at": started.isoformat(),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "tabs": index,
    }
    (out_dir / "manifest.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"snapshot: {out_dir} ({len(index)} tabs)")
    return 0


# ---------------------------------------------------------------------------
# Snapshot loading and merge rules
# ---------------------------------------------------------------------------


def latest_snapshot() -> Path:
    candidates = sorted(path for path in SNAPSHOT_ROOT.glob("*") if (path / "manifest.json").exists())
    if not candidates:
        raise FileNotFoundError("no snapshot found; run `snapshot` first")
    return candidates[-1]


def read_snapshot(path: Optional[str]) -> tuple[Path, dict[str, Any]]:
    base = Path(path) if path else latest_snapshot()
    if base.is_file():  # allow passing manifest.json
        base = base.parent
    summary = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    tabs: dict[str, Any] = {}
    for entry in summary["tabs"]:
        payload = json.loads((base / entry["jsonl"]).read_text(encoding="utf-8").splitlines()[0])
        tabs[f"{entry['sheet']}/{entry['tab']}"] = payload
    return base, {"summary": summary, "tabs": tabs}


def _merge_emails(base: list[dict[str, Any]], incoming: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rank = {"unverified": 0, "unconfirmed": 1, "mx-candidate": 2, "verified-published": 3,
            "invalid": 4, "bounced": 5}
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for item in list(base) + list(incoming):
        key = item.get("address_normalized") or normalize_email(item.get("address", ""))
        if not key:
            continue
        normalized = {**item, "address_normalized": key}
        if key not in merged:
            merged[key] = normalized
            order.append(key)
            continue
        current = merged[key]
        if rank.get(normalized.get("status", ""), 0) > rank.get(current.get("status", ""), 0):
            current["status"] = normalized["status"]
        for field in ("label", "source", "verified_at", "last_bounced_at"):
            if not current.get(field) and normalized.get(field):
                current[field] = normalized[field]
        if not current.get("address") and normalized.get("address"):
            current["address"] = normalized["address"]
    return [merged[key] for key in order]


def _merge_phones(base: list[dict[str, Any]], incoming: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for item in list(base) + list(incoming):
        key = item.get("e164")
        if not key:
            continue
        if key not in merged:
            merged[key] = dict(item)
            order.append(key)
            continue
        current = merged[key]
        if current.get("status") not in ("verified", "bad") and item.get("status") in ("verified", "bad"):
            current["status"] = item["status"]
            current["source"] = item.get("source", "manual")
        for field in ("label", "raw", "source"):
            if not current.get(field) and item.get(field):
                current[field] = item[field]
    return [merged[key] for key in order]


def _merge_notes(base: list[dict[str, Any]], incoming: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen = {item.get("text") for item in base or []}
    out = list(base or [])
    for item in incoming or []:
        if item.get("text") not in seen:
            out.append(item)
            seen.add(item.get("text"))
    return out


def _merge_attributes(base: Optional[dict[str, Any]], incoming: Optional[dict[str, Any]]) -> dict[str, Any]:
    out = copy.deepcopy(base or {})
    for key, value in (incoming or {}).items():
        if key not in out or out[key] in (None, "", [], {}):
            out[key] = copy.deepcopy(value)
        elif isinstance(out[key], dict) and isinstance(value, dict):
            out[key] = _merge_attributes(out[key], value)
        elif isinstance(out[key], list) and isinstance(value, list):
            for item in value:
                if item not in out[key]:
                    out[key].append(copy.deepcopy(item))
        # existing non-empty scalar wins (human/Mongo value)
    return out


def _merge_pipeline(base: Optional[dict[str, Any]], incoming: Optional[dict[str, Any]]) -> dict[str, Any]:
    out = copy.deepcopy(base or {})
    for key, value in (incoming or {}).items():
        if value in (None, "", [], {}):
            continue
        if key not in out or out[key] in (None, "", [], {}):
            out[key] = value
    return out


def _merge_legacy(base: Iterable[dict[str, Any]], incoming: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str, int, str]] = set()
    for entry in list(base or []) + list(incoming or []):
        key = (entry.get("sheet_id"), entry.get("tab"), entry.get("row"), entry.get("key"))
        if key not in seen:
            seen.add(key)  # type: ignore[arg-type]
            out.append(dict(entry))
    return out


def _merge_org_doc(base: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    emails = _merge_emails(base.get("emails", []), incoming.get("emails", []))
    phones = _merge_phones(base.get("phones", []), incoming.get("phones", []))
    notes = _merge_notes(base.get("notes", []), incoming.get("notes", []))
    attributes = _merge_attributes(base.get("attributes"), incoming.get("attributes"))
    pipeline = _merge_pipeline(base.get("pipeline"), incoming.get("pipeline"))
    tags = list(dict.fromkeys([*(base.get("tags") or []), *(incoming.get("tags") or [])]))
    if emails or "emails" in base:
        out["emails"] = emails
    if phones or "phones" in base:
        out["phones"] = phones
    if notes or "notes" in base:
        out["notes"] = notes
    if attributes or "attributes" in base:
        out["attributes"] = attributes
    if pipeline or "pipeline" in base:
        out["pipeline"] = pipeline
    if tags or "tags" in base:
        out["tags"] = tags
    out["legacy"] = _merge_legacy(base.get("legacy", []), incoming.get("legacy", []))
    # A domain-derived placeholder name loses its tag as soon as a real company
    # name wins the merge (the 448 sponsor rows present in both tabs).
    chosen_name = out.get("name") or ""
    if out.get("tags") and chosen_name and (" " in chosen_name or "." not in chosen_name):
        out["tags"] = [tag for tag in out["tags"] if tag != "name-from-domain"]
    for field in ("website", "domain_normalized", "slug", "contact", "social", "address"):
        if not out.get(field) and incoming.get(field):
            out[field] = copy.deepcopy(incoming[field])
    if not out.get("name") and incoming.get("name"):
        out["name"] = incoming["name"]
    if not out.get("name_normalized") and incoming.get("name_normalized"):
        out["name_normalized"] = incoming["name_normalized"]
    if not out.get("dedupe_key") and incoming.get("dedupe_key"):
        out["dedupe_key"] = incoming["dedupe_key"]
    # A domain-derived placeholder name is replaced by a real one.
    if base.get("tags") and "name-from-domain" in base.get("tags", []) and incoming.get("name") \
            and "." not in incoming["name"]:
        out["name"] = incoming["name"]
        out["name_normalized"] = incoming.get("name_normalized", normalize_name(incoming["name"]))
        out["tags"] = [tag for tag in out["tags"] if tag != "name-from-domain"]
    return out


def _merge_person_doc(base: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    emails = _merge_emails(base.get("emails", []), incoming.get("emails", []))
    phones = _merge_phones(base.get("phones", []), incoming.get("phones", []))
    attributes = _merge_attributes(base.get("attributes"), incoming.get("attributes"))
    if emails or "emails" in base:
        out["emails"] = emails
    if phones or "phones" in base:
        out["phones"] = phones
    if attributes or "attributes" in base:
        out["attributes"] = attributes
    out["roles"] = list(dict.fromkeys([*(base.get("roles") or []), *(incoming.get("roles") or [])]))
    out["legacy"] = _merge_legacy(base.get("legacy", []), incoming.get("legacy", []))
    base_name = (base.get("name") or {}).get("full", "")
    incoming_name = (incoming.get("name") or {}).get("full", "")
    if ("@" in base_name or not base_name) and incoming_name and "@" not in incoming_name:
        out["name"] = copy.deepcopy(incoming.get("name"))
        out["name_normalized"] = incoming.get("name_normalized", normalize_name(incoming_name))
    return out


def _merge_forms_doc(base: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    rank = {"pending": 0, "skipped": 1, "failed": 2, "requires_w9": 3, "submitted": 4}
    if rank.get(incoming.get("status", ""), 0) > rank.get(out.get("status", ""), 0):
        out["status"] = incoming["status"]
    attempts: list[dict[str, Any]] = []
    seen: set[tuple] = set()
    for attempt in list(base.get("attempts") or []) + list(incoming.get("attempts") or []):
        key = (attempt.get("at"), attempt.get("status"), attempt.get("form_url"), attempt.get("error"))
        if key not in seen:
            seen.add(key)
            attempts.append(attempt)
    out["attempts"] = attempts
    out["legacy"] = _merge_legacy(base.get("legacy", []), incoming.get("legacy", []))
    for field in ("submitted_at", "agent", "company"):
        if not out.get(field) and incoming.get(field):
            out[field] = incoming[field]
    return out


def _group_records(records: list[dict[str, Any]]):
    groups: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    rejected: list[dict[str, Any]] = []
    for record in records:
        entity = record.get("entity")
        if entity == "rejected":
            rejected.append(record)
            continue
        if entity == "organizations":
            key = ("organizations", record["kind"], record["doc"]["dedupe_key"])
        elif entity == "people":
            key = ("people", record["key"])
        else:
            key = (entity, record["key"])
        groups[key].append(record)
    return groups, rejected


def _merge_groups(groups: dict[tuple, list[dict[str, Any]]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    merged: list[dict[str, Any]] = []
    duplicates: list[dict[str, Any]] = []
    for key, records in groups.items():
        entity = key[0]
        doc = copy.deepcopy(records[0]["doc"])
        for record in records[1:]:
            if entity == "organizations":
                doc = _merge_org_doc(doc, record["doc"])
            elif entity == "people":
                doc = _merge_person_doc(doc, record["doc"])
            elif entity == "forms":
                doc = _merge_forms_doc(doc, record["doc"])
            else:
                doc["legacy"] = _merge_legacy(doc.get("legacy", []), record["doc"].get("legacy", []))
        legacy = _merge_legacy(doc.get("legacy", []), [entry for record in records for entry in record.get("legacy", [])])
        doc["legacy"] = legacy
        if entity == "outreach":
            doc["sequence"] = min((record["doc"].get("sequence") or 0 for record in records), default=1)
            if len(records) > 1:
                doc["repeat_count"] = len(records)
                doc["merged_legacy"] = [dict(entry) for entry in legacy]
        if len(records) > 1:
            duplicates.append(
                {
                    "entity": entity,
                    "kind": key[1] if entity == "organizations" else "",
                    "key": key[2] if entity == "organizations" else key[1],
                    "rows": len(records),
                    "chosen_name": (doc.get("name") or {}).get("full")
                    if isinstance(doc.get("name"), dict)
                    else doc.get("name", ""),
                    "source_rows": [entry.get("row") for entry in legacy],
                }
            )
        merged.append({"entity": entity, "key": key, "doc": doc, "source_rows": len(records)})
    return merged, duplicates


def _transform_snapshot(snapshot: dict[str, Any], *, entity: Optional[str] = None, limit: Optional[int] = None):
    records: list[dict[str, Any]] = []
    per_tab: list[dict[str, Any]] = []
    for spec in manifest.TABS:
        payload = snapshot["tabs"].get(spec.key)
        if payload is None:
            raise RuntimeError(f"snapshot is missing {spec.key}")
        if spec.skip:
            per_tab.append({"spec": spec, "rows": len(payload.get("rows", [])), "records": 0,
                            "rejected": 0, "skipped": True})
            continue
        current = dict(payload)
        rows = current.get("rows", [])
        if limit:
            rows = rows[:limit]
        current["rows"] = rows
        produced = transforms.transform_tab(spec, current)
        rejected = [record for record in produced if record.get("entity") == "rejected"]
        kept = [record for record in produced if record.get("entity") != "rejected"]
        if entity:
            kept = [record for record in kept if record.get("entity") == entity]
        records.extend(kept)
        per_tab.append({"spec": spec, "rows": len(rows), "records": len(kept),
                        "rejected": len(rejected), "skipped": False})
        records.extend({"entity": "rejected", "reason": record.get("reason"),
                        "legacy": record.get("legacy", []), "spec": spec} for record in rejected)
    return records, per_tab


# ---------------------------------------------------------------------------
# Seeds
# ---------------------------------------------------------------------------

CAMPAIGN_SEEDS = (
    ("nonprofits-2026", "Nonprofit outreach 2026", "nonprofit_applications", {"kinds": ["nonprofit"]}),
    ("consulting-2026", "Consulting firm outreach 2026", "consulting_outreach", {"kinds": ["consulting_firm"]}),
    ("venue-2026", "Venue search 2026", "venue_search", {"kinds": ["venue"]}),
    ("sponsors-2026", "Sponsor outreach 2026", "sponsor_outreach", {"kinds": ["sponsor_prospect"]}),
    ("alumni-2026", "Alumni outreach 2026", "volunteer_recruitment", {"roles": ["alumni"]}),
    ("volunteer-2026", "Volunteer recruitment 2026", "volunteer_recruitment", {"roles": ["volunteer"]}),
    ("university-2026", "University career centers 2026", "volunteer_recruitment",
     {"kinds": ["college"], "filter": {"tags": ["career-center"]}}),
    ("college-2026", "College department outreach 2026", "volunteer_recruitment",
     {"kinds": ["college"], "filter": {"tags": ["college-department"]}}),
    ("student-groups-2026", "Student group outreach 2026", "volunteer_recruitment",
     {"kinds": ["student_group"]}),
    ("volunteer-channels-2026", "Volunteer channel campaign 2026", "volunteer_recruitment", {}),
    ("sponsor-forms-2026", "Sponsorship form submissions 2026", "form_fill",
     {"kinds": ["sponsor_prospect"]}),
)


def seed_campaigns() -> None:
    for slug, name, kind, audience in CAMPAIGN_SEEDS:
        campaigns.upsert_campaign(
            {
                "slug": slug,
                "name": name,
                "kind": kind,
                "year": 2026,
                "status": "active",
                "audience": audience,
                "signup_url": "https://givebutter.com/WlAKAi",
                "utm_campaign": "volunteer2026",
            }
        )


def seed_settings() -> None:
    for key, value in transforms.settings_seeds(REPO_ROOT).items():
        if settings.get_setting(key) is None:
            settings.set_setting(key, value)


# ---------------------------------------------------------------------------
# Load
# ---------------------------------------------------------------------------


def _fetch_existing(collection, field: str, values: list[Any]) -> dict[Any, dict[str, Any]]:
    found: dict[Any, dict[str, Any]] = {}
    for start in range(0, len(values), 500):
        chunk = values[start : start + 500]
        for doc in collection.find({field: {"$in": chunk}}):
            found[doc.get(field)] = doc
    return found


def _fetch_existing_people(db, docs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    by_email: dict[str, dict[str, Any]] = {}
    emails = [
        item["address_normalized"]
        for doc in docs
        for item in doc.get("emails", [])
        if item.get("address_normalized")
    ]
    for start in range(0, len(emails), 500):
        chunk = emails[start : start + 500]
        for doc in db["people"].find({"emails.address_normalized": {"$in": chunk}}):
            for item in doc.get("emails", []):
                if item.get("address_normalized") in chunk:
                    by_email[item["address_normalized"]] = doc
    return by_email


def _bulk(collection, ops: list[UpdateOne]) -> int:
    written = 0
    for start in range(0, len(ops), 500):
        chunk = ops[start : start + 500]
        if chunk:
            collection.bulk_write(chunk, ordered=False)
            written += len(chunk)
    return written


def apply_load(snapshot: dict[str, Any], *, entity: Optional[str] = None, limit: Optional[int] = None) -> dict[str, Any]:
    db = get_db()
    now = utcnow()
    records, per_tab = _transform_snapshot(snapshot, entity=entity, limit=limit)
    rejects = [record for record in records if record.get("entity") == "rejected"]
    records = [record for record in records if record.get("entity") != "rejected"]
    groups, _ = _group_records(records)
    merged, duplicates = _merge_groups(groups)

    if not entity:
        seed_campaigns()
        seed_settings()

    written = 0
    counts_by_entity: Counter[str] = Counter()
    orgs = [item["doc"] for item in merged if item["entity"] == "organizations"]
    people = [item["doc"] for item in merged if item["entity"] == "people"]

    if orgs:
        existing = _fetch_existing(db["organizations"], "dedupe_key", [doc["dedupe_key"] for doc in orgs])
        ops = []
        for doc in orgs:
            current = existing.get(doc["dedupe_key"])
            if current:
                merged_doc = _merge_org_doc(current, doc)
                payload = {k: v for k, v in merged_doc.items() if k not in ("_id", "created_at", "schema_version")}
                payload["updated_at"] = now
                ops.append(UpdateOne({"_id": current["_id"]}, {"$set": payload}))
            else:
                payload = {**doc, "updated_at": now}
                ops.append(UpdateOne({"dedupe_key": doc["dedupe_key"]},
                                     {"$set": payload, "$setOnInsert": {"created_at": now, "schema_version": 1}},
                                     upsert=True))
        written += _bulk(db["organizations"], ops)
        counts_by_entity["organizations"] = len(orgs)

    if people:
        existing_people = _fetch_existing_people(db, people)
        ops = []
        for doc in people:
            email = next((item["address_normalized"] for item in doc.get("emails", [])), "")
            current = existing_people.get(email) if email else None
            if current is None and doc.get("dedupe_key"):
                current = db["people"].find_one({"dedupe_key": doc["dedupe_key"]})
            if current:
                merged_doc = _merge_person_doc(current, doc)
                payload = {k: v for k, v in merged_doc.items() if k not in ("_id", "created_at", "schema_version")}
                payload["updated_at"] = now
                ops.append(UpdateOne({"_id": current["_id"]}, {"$set": payload}))
            else:
                payload = {**doc, "updated_at": now}
                ops.append(UpdateOne({"dedupe_key": doc["dedupe_key"]},
                                     {"$set": payload, "$setOnInsert": {"created_at": now, "schema_version": 1}},
                                     upsert=True))
        written += _bulk(db["people"], ops)
        counts_by_entity["people"] = len(people)

    outreach = [item["doc"] for item in merged if item["entity"] == "outreach"]
    if outreach:
        existing = _fetch_existing(db["outreach"], "event_key", [doc["event_key"] for doc in outreach])
        ops = []
        for doc in outreach:
            payload = {**doc, "updated_at": now}
            current = existing.get(doc["event_key"])
            if current:
                ops.append(UpdateOne({"_id": current["_id"]},
                                     {"$addToSet": {"legacy": {"$each": doc.get("legacy", [])}},
                                      "$set": {"updated_at": now}}))
            else:
                ops.append(UpdateOne({"event_key": doc["event_key"]},
                                     {"$set": payload, "$setOnInsert": {"created_at": now, "schema_version": 1}},
                                     upsert=True))
        written += _bulk(db["outreach"], ops)
        counts_by_entity["outreach"] = len(outreach)

    channels = [item["doc"] for item in merged if item["entity"] == "channels"]
    if channels:
        existing = _fetch_existing(db["channels"], "channel_id", [doc["channel_id"] for doc in channels])
        ops = []
        for doc in channels:
            payload = {**doc, "updated_at": now}
            current = existing.get(doc["channel_id"])
            if current:
                ops.append(UpdateOne({"_id": current["_id"]},
                                     {"$addToSet": {"legacy": {"$each": doc.get("legacy", [])}},
                                      "$set": {"updated_at": now}}))
            else:
                ops.append(UpdateOne({"channel_id": doc["channel_id"]},
                                     {"$set": payload, "$setOnInsert": {"created_at": now, "schema_version": 1}},
                                     upsert=True))
        written += _bulk(db["channels"], ops)
        counts_by_entity["channels"] = len(channels)

    forms_docs = [item["doc"] for item in merged if item["entity"] == "forms"]
    if forms_docs:
        existing = _fetch_existing(db["forms"], "url_normalized", [doc["url_normalized"] for doc in forms_docs])
        ops = []
        for doc in forms_docs:
            payload = {**doc, "updated_at": now}
            current = existing.get(doc["url_normalized"])
            if current:
                merged_doc = _merge_forms_doc(current, doc)
                updates = {"updated_at": now,
                           "legacy": merged_doc.get("legacy", []),
                           "attempts": merged_doc.get("attempts", [])}
                if merged_doc.get("status") != current.get("status"):
                    updates["status"] = merged_doc["status"]
                ops.append(UpdateOne({"_id": current["_id"]}, {"$set": updates}))
            else:
                ops.append(UpdateOne({"url_normalized": doc["url_normalized"]},
                                     {"$set": payload, "$setOnInsert": {"created_at": now, "schema_version": 1}},
                                     upsert=True))
        written += _bulk(db["forms"], ops)
        counts_by_entity["forms"] = len(forms_docs)

    result = {
        "written": written,
        "counts": dict(counts_by_entity),
        "per_tab": [
            {
                "tab": item["spec"].key,
                "rows_read": item["rows"],
                "records": item["records"],
                "rejected": item["rejected"],
                "skipped": item["skipped"],
            }
            for item in per_tab
        ],
        "rejected": len(rejects),
        "duplicates": len(duplicates),
        "duplicate_groups": duplicates,
        "rejections": [
            {"reason": record.get("reason"), "legacy": record.get("legacy", [])} for record in rejects
        ],
    }
    return result


def cmd_load(args: argparse.Namespace) -> int:
    base, snapshot = read_snapshot(args.snapshot)
    if args.prune:
        if not args.yes:
            print("--prune requires --yes; nothing was changed", file=sys.stderr)
            return 2
        print("prune is report-only in PRD 25; no document is ever deleted", file=sys.stderr)

    records, per_tab = _transform_snapshot(snapshot, entity=args.entity, limit=args.limit)
    rejected = [record for record in records if record.get("entity") == "rejected"]
    records = [record for record in records if record.get("entity") != "rejected"]
    groups, _ = _group_records(records)
    merged, duplicates = _merge_groups(groups)
    totals: Counter[str] = Counter(item["entity"] for item in merged)
    print(f"snapshot: {base}")
    for item in per_tab:
        spec = item["spec"]
        status = "skip" if item["skipped"] else f"{item['rows']} rows -> {item['records']} records"
        print(f"  {spec.key:45s} {status}" + (f" ({item['rejected']} rejected)" if item["rejected"] else ""))
    print(f"entity totals: {dict(totals)}")
    print(f"rejected rows: {len(rejected)}; merged groups: {len(duplicates)}")
    if not args.apply:
        print("dry-run: nothing written (use --apply)")
        return 0

    run_id = runs.start_run(
        "sheet_import",
        {"snapshot": str(base), "entity": args.entity, "limit": args.limit, "prune": bool(args.prune)},
    )
    status = "ok"
    error: Optional[str] = None
    try:
        result = apply_load(snapshot, entity=args.entity, limit=args.limit)
        counts_doc = {
            "read": sum(item["rows_read"] for item in result["per_tab"]),
            "written": result["written"],
            "skipped": result["rejected"],
            "errors": result["rejected"],
            "merged": result["duplicates"],
        }
        print(f"applied: {result['written']} documents written/updated")
        print(f"per-collection: {result['counts']}")
        runs.finish_run(run_id, "ok", counts_doc)
    except Exception as exc:  # noqa: BLE001 - recorded in the run doc, then re-raised
        status = "failed"
        error = f"{type(exc).__name__}: {exc}"
        runs.finish_run(run_id, "failed", {"read": 0}, error=error)
        raise
    finally:
        if status != "ok":
            print(f"load failed: {error}", file=sys.stderr)
    return 0


# ---------------------------------------------------------------------------
# Verify
# ---------------------------------------------------------------------------


def _provenance_by_tab(db) -> tuple[dict[tuple[str, str], set[int]], dict[tuple[str, str, int], set[str]]]:
    per_tab: dict[tuple[str, str], set[int]] = defaultdict(set)
    owners: dict[tuple[str, str, int], set[str]] = defaultdict(set)
    for name in ("organizations", "people", "outreach", "channels", "forms"):
        pipeline = [
            {"$unwind": "$legacy"},
            {"$group": {
                "_id": {
                    "sheet_id": "$legacy.sheet_id",
                    "tab": "$legacy.tab",
                    "row": "$legacy.row",
                }
            }},
        ]
        for row in db[name].aggregate(pipeline, allowDiskUse=True):
            key = row["_id"]
            if not key.get("tab"):
                continue
            per_tab[(key["sheet_id"], key["tab"])].add(key["row"])
            owners[(key["sheet_id"], key["tab"], key["row"])].add(name)
    return per_tab, owners


def _unique_problems(db, spec) -> list[str]:
    problems: list[str] = []
    for index in spec.indexes:
        if not index.unique:
            continue
        field_map = {
            f"k{position}": (
                {"$getField": {"field": field, "input": "$$ROOT"}}
                if "." in field
                else f"${field}"
            )
            for position, (field, _) in enumerate(index.keys)
        }
        first_field = index.keys[0][0]
        if index.sparse and "." in first_field:
            values = [v for v in db[spec.name].distinct(first_field) if v not in (None, "")]
            if len(values) != len(set(values)):
                problems.append(f"{spec.name}.{index.name}: duplicate key in {first_field}")
            continue
        match: dict[str, Any] = {}
        if index.sparse:
            match[first_field] = {"$exists": True, "$ne": None}
        pipeline = []
        if match:
            pipeline.append({"$match": match})
        pipeline.extend([
            {"$group": {"_id": field_map, "n": {"$sum": 1}}},
            {"$match": {"n": {"$gt": 1}}},
            {"$limit": 1},
        ])
        duplicate = next(iter(db[spec.name].aggregate(pipeline, allowDiskUse=True)), None)
        if duplicate:
            problems.append(f"{spec.name}.{index.name}: duplicate key {duplicate['_id']!r}")
    return problems


def _write_report(
    path: Path,
    *,
    snapshot_name: str,
    tab_results: list[dict[str, Any]],
    collection_counts: dict[str, int],
    expected: dict[str, int],
    orphans: list[str],
    duplicates: list[dict[str, Any]],
    problems: list[str],
    ok: bool,
) -> str:
    lines = [
        "# MongoDB import reconciliation",
        "",
        f"- Snapshot: `{snapshot_name}`",
        f"- Generated: {datetime.now(timezone.utc).isoformat()}",
        f"- Result: **{'PASS' if ok else 'FAIL'}**",
        "",
        "## Per-tab reconciliation",
        "",
        "| Sheet | Tab | Rows read | Provenance rows | Rejected | Result |",
        "|---|---|---:|---:|---:|---|",
    ]
    for row in tab_results:
        if row["skipped"]:
            lines.append(
                f"| {row['sheet']} | {row['tab']} | {row['rows']} | — | — | SKIP ({row['reason']}) |"
            )
        else:
            lines.append(
                f"| {row['sheet']} | {row['tab']} | {row['rows']} | {row['provenance']} | "
                f"{row['rejected']} | {'PASS' if row['ok'] else 'FAIL'} |"
            )
    lines += [
        "",
        "## Collection totals",
        "",
        "| Collection | Documents | Expected from snapshot |",
        "|---|---:|---:|",
    ]
    for name in COLLECTIONS:
        lines.append(f"| {name} | {collection_counts.get(name, 0)} | {expected.get(name, 0)} |")
    lines += [
        "",
        "## Warnings",
        "",
        f"- Ledger emails with no matching organization/person (orphans): {len(orphans)} "
        "(warning, not a failure — historical bounces deleted rows).",
        f"- Merged source groups: {len(duplicates)}.",
        "",
    ]
    if problems:
        lines.append("## Problems")
        lines.append("")
        for problem in problems:
            lines.append(f"- {problem}")
        lines.append("")
    text = "\n".join(lines)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return text


def cmd_verify(args: argparse.Namespace) -> int:
    base, snapshot = read_snapshot(args.snapshot)
    try:
        db = get_db()
        db.command("ping")
    except PyMongoError as exc:
        print(f"verify: cannot connect: {exc}", file=sys.stderr)
        return 2

    records, per_tab = _transform_snapshot(snapshot)
    rejected = [record for record in records if record.get("entity") == "rejected"]
    kept = [record for record in records if record.get("entity") != "rejected"]
    groups, _ = _group_records(kept)
    merged, duplicates = _merge_groups(groups)
    expected = Counter(item["entity"] for item in merged)

    provenance, owners = _provenance_by_tab(db)
    problems: list[str] = []
    tab_results: list[dict[str, Any]] = []
    rejected_by_tab: Counter[tuple[str, str]] = Counter()
    for record in rejected:
        legacy = (record.get("legacy") or [{}])[0]
        rejected_by_tab[(legacy.get("sheet_id", ""), legacy.get("tab", ""))] += 1

    for item in per_tab:
        spec = item["spec"]
        if item["skipped"]:
            tab_results.append({"sheet": spec.sheet, "tab": spec.tab, "rows": item["rows"],
                                "skipped": True, "reason": spec.skip, "provenance": 0,
                                "rejected": 0, "ok": True})
            continue
        key = (spec.sheet_id, spec.tab)
        found = len(provenance.get(key, set()))
        rejected_count = rejected_by_tab.get(key, 0)
        expected_rows = item["rows"] - rejected_count
        ok = found == expected_rows
        if not ok:
            problems.append(f"{spec.key}: provenance {found} != expected {expected_rows}")
        tab_results.append({"sheet": spec.sheet, "tab": spec.tab, "rows": item["rows"],
                            "skipped": False, "reason": "", "provenance": found,
                            "rejected": rejected_count, "ok": ok})

    # No provenance tuple may belong to two collections.
    for key, names in owners.items():
        if len(names) > 1:
            problems.append(f"provenance {key} appears in multiple collections: {sorted(names)}")

    for spec in COLLECTIONS.values():
        problems.extend(_unique_problems(db, spec))

    # Nonprofit integrity.
    charity_rows = next((item["rows"] for item in per_tab if item["spec"].key == "charities/Filtered Charities"), 0)
    charity_ids = db["organizations"].distinct("attributes.charity_id", {"kind": "nonprofit"})
    charity_ids = [value for value in charity_ids if value]
    if charity_rows and len(charity_ids) != charity_rows:
        problems.append(f"nonprofit charity_id distinct {len(charity_ids)} != {charity_rows}")

    # Ledger campaign integrity + normalized recipient consistency.
    campaign_slugs = set(db["campaigns"].distinct("slug"))
    outreach_slugs = set(db["outreach"].distinct("campaign_slug"))
    missing_campaigns = outreach_slugs - campaign_slugs
    if missing_campaigns:
        problems.append(f"outreach references missing campaigns: {sorted(missing_campaigns)}")
    bad_recipients = 0
    for doc in db["outreach"].find({"channel": "email"}, {"recipient": 1}):
        recipient = doc.get("recipient") or {}
        if recipient.get("email") and recipient.get("email_normalized") != normalize_email(recipient["email"]):
            bad_recipients += 1
    if bad_recipients:
        problems.append(f"{bad_recipients} outreach docs have inconsistent normalized emails")

    # Orphans (warning only).
    ledger_emails = set(db["outreach"].distinct("recipient.email_normalized"))
    org_emails = set(db["organizations"].distinct("emails.address_normalized"))
    person_emails = set(db["people"].distinct("emails.address_normalized"))
    orphans = sorted(email for email in ledger_emails if email and email not in (org_emails | person_emails))

    report_dir = Path(args.out) if args.out else REPORT_ROOT / utc_stamp()
    report_dir.mkdir(parents=True, exist_ok=True)
    with (report_dir / "orphans.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["email"])
        writer.writerows([[email] for email in orphans])
    with (report_dir / "duplicates.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["entity", "kind", "key", "rows", "chosen_name", "source_rows"])
        for row in duplicates:
            writer.writerow([row["entity"], row["kind"], row["key"], row["rows"],
                             row["chosen_name"], row["source_rows"]])

    collection_counts = counts(db)
    ok = not problems
    text = _write_report(
        report_dir / "reconciliation.md",
        snapshot_name=base.name,
        tab_results=tab_results,
        collection_counts=collection_counts,
        expected=dict(expected),
        orphans=orphans,
        duplicates=duplicates,
        problems=problems,
        ok=ok,
    )
    # The committed report is aggregate-only (no email addresses).
    import_report = REPO_ROOT / "docs" / "mongo-migration" / "import-report.md"
    import_report.parent.mkdir(parents=True, exist_ok=True)
    import_report.write_text(text, encoding="utf-8")

    for row in tab_results:
        if row["skipped"]:
            print(f"SKIP {row['sheet']}/{row['tab']} ({row['reason']})")
        else:
            print(f"{'PASS' if row['ok'] else 'FAIL'} {row['sheet']}/{row['tab']}: "
                  f"{row['provenance']}/{row['rows'] - row['rejected']} provenance")
    print(f"collections: {collection_counts}")
    print(f"orphans: {len(orphans)} (warning); duplicate groups: {len(duplicates)}")
    if problems:
        for problem in problems:
            print(f"problem: {problem}", file=sys.stderr)
        print(f"verify: FAIL ({len(problems)} problems)")
        return 1
    print("verify: PASS")
    return 0


def cmd_all(args: argparse.Namespace) -> int:
    rc = cmd_snapshot(argparse.Namespace(sheet=None, tab=None, out=None))
    if rc:
        return rc
    return cmd_load(argparse.Namespace(entity=None, apply=args.apply, limit=None, prune=False,
                                       yes=False, snapshot=None))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tools/migrate_sheets.py", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    snapshot = sub.add_parser("snapshot", help="read every manifest tab into migration/snapshots")
    snapshot.add_argument("--sheet")
    snapshot.add_argument("--tab")
    snapshot.add_argument("--out")
    snapshot.set_defaults(func=cmd_snapshot)

    load = sub.add_parser("load", help="transform the latest snapshot into MongoDB")
    load.add_argument("--entity")
    load.add_argument("--apply", action="store_true")
    load.add_argument("--limit", type=int)
    load.add_argument("--prune", action="store_true")
    load.add_argument("--yes", action="store_true")
    load.add_argument("--snapshot")
    load.set_defaults(func=cmd_load)

    verify = sub.add_parser("verify", help="reconcile a snapshot against MongoDB")
    verify.add_argument("--out")
    verify.add_argument("--snapshot")
    verify.set_defaults(func=cmd_verify)

    all_cmd = sub.add_parser("all", help="snapshot then load")
    all_cmd.add_argument("--apply", action="store_true")
    all_cmd.set_defaults(func=cmd_all)
    return parser


def main(argv: Optional[Iterable[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
