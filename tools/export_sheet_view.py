#!/usr/bin/env python3
"""Read-only Google Sheet mirror of MongoDB (PRD 30).

This is the only remaining Google Sheets *writer*.  It is a projection, so a
full ``clear()`` + rewrite is correct here; edits made in the mirror are
overwritten on the next export.

    python tools/export_sheet_view.py --spreadsheet-id <id> --dry-run
    python tools/export_sheet_view.py --spreadsheet-id <id>
    python tools/export_sheet_view.py --create "SGC Mirror (read-only)"
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sgc.db import get_db  # noqa: E402

TABS = ("README", "Organizations", "People", "Outreach", "Channels", "Forms", "Suppressions", "Runs")
CHUNK = 5000


def _fmt(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return "; ".join(_fmt(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, sort_keys=True, default=str)
    return str(value)


def _emails(org: dict) -> str:
    return ", ".join(item.get("address", "") for item in org.get("emails", []) if item.get("address"))


def _phones(org: dict) -> str:
    return ", ".join(item.get("e164", "") for item in org.get("phones", []) if item.get("e164"))


def projections(db) -> dict[str, list[list[str]]]:
    rows: dict[str, list[list[str]]] = {}
    rows["Organizations"] = [["kind", "name", "website", "emails", "phones", "city", "stage", "priority", "last_contacted_at"]]
    for org in db["organizations"].find().sort("name_normalized", 1):
        pipeline = org.get("pipeline") or {}
        rows["Organizations"].append([
            _fmt(org.get("kind")), _fmt(org.get("name")), _fmt(org.get("website")),
            _emails(org), _phones(org), _fmt((org.get("address") or {}).get("city")),
            _fmt(pipeline.get("stage")), _fmt(pipeline.get("priority")),
            _fmt(pipeline.get("last_contacted_at")),
        ])

    rows["People"] = [["name", "roles", "emails", "phones", "linkedin"]]
    for person in db["people"].find().sort("name_normalized", 1):
        rows["People"].append([
            _fmt((person.get("name") or {}).get("full")), _fmt(person.get("roles")),
            _emails(person), _phones(person), _fmt(person.get("linkedin")),
        ])

    rows["Outreach"] = [["at", "campaign", "channel", "status", "org", "email", "subject", "message_id"]]
    for event in db["outreach"].find().sort([("at", -1), ("_id", 1)]):
        recipient = event.get("recipient") or {}
        rows["Outreach"].append([
            _fmt(event.get("at")), _fmt(event.get("campaign_slug")), _fmt(event.get("channel")),
            _fmt(event.get("status")), _fmt(event.get("org_kind")), _fmt(recipient.get("email")),
            _fmt((event.get("template") or {}).get("subject")),
            _fmt((event.get("message") or {}).get("message_id")),
        ])

    rows["Channels"] = [["priority", "channel_id", "name", "platform", "status", "target_url", "tracked_link"]]
    for channel in db["channels"].find().sort([("priority", 1), ("_id", 1)]):
        rows["Channels"].append([
            _fmt(channel.get("priority")), _fmt(channel.get("channel_id")), _fmt(channel.get("name")),
            _fmt(channel.get("platform")), _fmt(channel.get("status")),
            _fmt(channel.get("target_url")), _fmt(channel.get("tracked_link")),
        ])

    rows["Forms"] = [["company", "url", "status", "submitted_at"]]
    for form in db["forms"].find().sort("company", 1):
        rows["Forms"].append([
            _fmt(form.get("company")), _fmt(form.get("url")), _fmt(form.get("status")),
            _fmt(form.get("submitted_at")),
        ])

    rows["Suppressions"] = [["email_normalized", "reason", "active", "at", "source"]]
    for suppression in db["suppressions"].find().sort("at", -1):
        rows["Suppressions"].append([
            _fmt(suppression.get("email_normalized")), _fmt(suppression.get("reason")),
            _fmt(suppression.get("active")), _fmt(suppression.get("at")),
            _fmt(suppression.get("source")),
        ])

    rows["Runs"] = [["kind", "status", "started_at", "finished_at", "counts"]]
    for run in db["runs"].find().sort([("started_at", -1), ("_id", 1)]):
        rows["Runs"].append([
            _fmt(run.get("kind")), _fmt(run.get("status")), _fmt(run.get("started_at")),
            _fmt(run.get("finished_at")), _fmt(run.get("counts")),
        ])

    rows["README"] = [
        ["Seattle GiveCamp — read-only MongoDB mirror"],
        [f"Generated {datetime.now(timezone.utc).isoformat()} from database {db.name}."],
        ["This sheet is a projection. Edit via `python -m sgc.cli`; changes here are overwritten."],
        ["See docs/mongo-migration/sheets-retired.md for the archive and restore procedure."],
    ]
    return rows


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--spreadsheet-id")
    target.add_argument("--create", metavar="TITLE")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--only", help="comma-separated tab names, e.g. channels,outreach")
    args = parser.parse_args(list(argv) if argv is not None else None)

    db = get_db()
    rows = projections(db)
    only = {name.strip().lower() for name in (args.only or "").split(",") if name.strip()}
    for name in TABS:
        count = max(0, len(rows[name]) - 1) if name != "README" else len(rows[name])
        print(f"{name:14s} {count:8d}")
    if args.dry_run:
        print("dry-run: no spreadsheet written")
        return 0

    from gspread import service_account as gs_service_account

    service_account = str(REPO_ROOT / "GMailer" / "seattlegivecamp-1373-0bf9a18afc34.json")
    gc = gs_service_account(filename=service_account)
    if args.create:
        # The client's create() uses the Drive API, which this project's service
        # account is not allowed to enable.  The Sheets API can create an empty
        # spreadsheet with only the spreadsheets scope.
        import requests
        from google.auth.transport.requests import Request
        from google.oauth2.service_account import Credentials

        credentials = Credentials.from_service_account_file(
            service_account, scopes=["https://www.googleapis.com/auth/spreadsheets"]
        )
        credentials.refresh(Request())
        response = requests.post(
            "https://sheets.googleapis.com/v4/spreadsheets",
            headers={"Authorization": f"Bearer {credentials.token}"},
            json={"properties": {"title": args.create}},
            timeout=30,
        )
        if response.status_code >= 400:
            print(f"create failed: {response.status_code} {response.text[:300]}", file=sys.stderr)
            return 2
        spreadsheet_id = response.json()["spreadsheetId"]
        book = gc.open_by_key(spreadsheet_id)
        print(f"created spreadsheet: https://docs.google.com/spreadsheets/d/{spreadsheet_id}/edit")
    else:
        book = gc.open_by_key(args.spreadsheet_id)
        print(f"opened spreadsheet: {book.url}")

    existing = {ws.title: ws for ws in book.worksheets()}
    for name in TABS:
        if only and name.lower() not in only:
            continue
        values = rows[name]
        ws = existing.get(name)
        if ws is None:
            ws = book.add_worksheet(title=name, rows=max(1, len(values)), cols=max(1, max(len(row) for row in values)))
        ws.clear()
        for start in range(0, len(values), CHUNK):
            chunk = values[start : start + CHUNK]
            ws.update(values=chunk, range_name=f"A{start + 1}", raw=True)
        print(f"  {name}: {len(values)} row(s)")
    print(f"mirror: {book.url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
