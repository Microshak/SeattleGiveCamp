#!/usr/bin/env python3
"""
nonprofit_engage.py — prep nonprofits for the GiveButter Engage email campaign.

Phase 1 (this file): read the nonprofit sheet, dedupe + filter (same rules as
GMailer), and emit a CSV ready to import as GiveButter contacts.

Usage:
  python3 nonprofit_engage.py --dry-run   # report counts only, no CSV
  python3 nonprofit_engage.py             # write nonprofit_import.csv
"""

import argparse
import csv
import os
import re
import sys
from pathlib import Path

import gspread
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent

# Reuse the GMailer nonprofit config.
load_dotenv(REPO_ROOT / "GMailer" / ".env")

SHEET_URL = os.getenv("GOOGLE_SHEET_URL", "").strip()
SHEET_NAME = os.getenv("GOOGLE_SHEET_NAME", "Filtered Charities").strip()
TRACKING_TAB = os.getenv("OUTREACH_TRACKING_TAB", "Outreach Tracking").strip()
SERVICE_ACCOUNT_FILE = os.getenv("SERVICE_ACCOUNT_FILE", "seattlegivecamp-1373-0bf9a18afc34.json").strip()
FILTER = os.getenv("FILTER", "TRUE").strip().upper() == "TRUE"

OUTPUT_CSV = PROJECT_ROOT / "nonprofit_import.csv"

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

# Same stop-word filter GMailer uses.
STOP_WORDS = [
    "pta", "ptsa", "sport", "soccer", "festival", "russian", "hindu", "christian", "jewish",
    "ball", "school", "booster", "grange", "tennis", "farm", "teacher", "pto", "derby", "china",
    "friend", "sanctuary", "lake", "kiwanis", "bbb", "city", "guild", "alliance", "ministry",
    "ministries", "society", "histor", "nnana", "hs", "bbq", "club", "choir", "trust", "pony",
    "horse", "scout", "church", "temple", "meditation", "center", "academy", "prayer", "heal",
    "christ", "foundation", "linux", "evangel", "ministr", "theater", "pentecostal", "holy",
    "college", "nieghborhood", "council", "home", "chorale", "cities", "P.T.A.", "P.T.S.A.", "riding",
    "dance", "parent", "lutheran", "baptist", "catholic", "evangelical", "music", "police",
    "fire", "faith",
]


def resolve_service_account_file() -> str:
    p = Path(SERVICE_ACCOUNT_FILE)
    if p.is_absolute() and p.exists():
        return str(p)
    # relative to GMailer/ (where .env lives)
    resolved = (REPO_ROOT / "GMailer" / SERVICE_ACCOUNT_FILE).resolve()
    if not resolved.exists():
        sys.exit(f"Service account file not found: {resolved}")
    return str(resolved)


def get_nonprofits():
    gc = gspread.service_account(filename=resolve_service_account_file())
    sh = gc.open_by_url(SHEET_URL)
    ws = sh.worksheet(SHEET_NAME)
    vals = ws.get_all_values()
    header = vals[0]
    try:
        email_idx = header.index("Email")
        name_idx = header.index("Name")
    except ValueError as e:
        sys.exit(f"Required column not found: {e}")

    rows = []
    invalid = 0
    for r in vals[1:]:
        email = (r[email_idx] if len(r) > email_idx else "").strip()
        name = (r[name_idx] if len(r) > name_idx else "").strip()
        if not email:
            continue
        if not EMAIL_RE.fullmatch(email):
            invalid += 1
            continue
        rows.append((name, email))

    # dedupe by email (case-insensitive), keep first
    seen = set()
    deduped = []
    dup = 0
    for name, email in rows:
        k = email.lower()
        if k in seen:
            dup += 1
            continue
        seen.add(k)
        deduped.append((name, email))

    # contacted emails from Outreach Tracking (column C, like GMailer)
    try:
        ot = sh.worksheet(TRACKING_TAB)
        ot_vals = ot.get_all_values()
        contacted = {r[2].strip().lower() for r in ot_vals[1:] if len(r) > 2 and r[2].strip()}
    except Exception as e:
        print(f"warning: could not read tracking tab ({e}); treating as empty")
        contacted = set()

    final = []
    filtered = 0
    skipped_contacted = 0
    for name, email in deduped:
        if email.lower() in contacted:
            skipped_contacted += 1
            continue
        if FILTER and any(w.lower() in name.lower() for w in STOP_WORDS):
            filtered += 1
            continue
        final.append((name, email))

    return {
        "rows": final,
        "total_raw": len(vals) - 1,
        "invalid_email": invalid,
        "duplicates": dup,
        "already_contacted": skipped_contacted,
        "filtered": filtered,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="report only, no CSV")
    args = ap.parse_args()

    info = get_nonprofits()
    rows = info["rows"]
    print(f"Filtered Charities rows: {info['total_raw']}")
    print(f"  invalid email: {info['invalid_email']}")
    print(f"  duplicates removed: {info['duplicates']}")
    print(f"  already contacted (tracking): {info['already_contacted']}")
    print(f"  stop-word filtered: {info['filtered']}")
    print(f"  → to email: {len(rows)}")

    if args.dry_run:
        return

    # GiveButter contact import format: email-only imports require an
    # "Email Subscription Status" column (true = subscribed); "Tags" applies
    # a comma-separated tag list so we can filter the audience by it.
    with open(OUTPUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Email Address", "Email Subscription Status", "Tags"])
        for _name, email in rows:
            w.writerow([email, "true", "nonprofit-2026"])
    print(f"wrote {OUTPUT_CSV} ({len(rows)} rows; Email Address + Email Subscription Status + Tags)")


if __name__ == "__main__":
    main()
