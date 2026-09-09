#!/usr/bin/env python3
"""Append the sent nonprofits to 'Outreach Tracking' (write-back, chunked)."""

import os
import sys
import time
from pathlib import Path

import gspread
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent
load_dotenv(REPO_ROOT / "GMailer" / ".env")

SHEET_URL = os.getenv("GOOGLE_SHEET_URL", "").strip()
TRACKING_TAB = os.getenv("OUTREACH_TRACKING_TAB", "Outreach Tracking").strip()
SERVICE_ACCOUNT_FILE = os.getenv("SERVICE_ACCOUNT_FILE", "seattlegivecamp-1373-0bf9a18afc34.json").strip()

from nonprofit_engage import get_nonprofits, resolve_service_account_file  # noqa: E402


def main() -> None:
    info = get_nonprofits()
    rows = info["rows"]
    print(f"to track: {len(rows)}")

    gc = gspread.service_account(filename=resolve_service_account_file())
    sh = gc.open_by_url(SHEET_URL)
    ot = sh.worksheet(TRACKING_TAB)

    batch = 500
    for i in range(0, len(rows), batch):
        chunk = rows[i : i + batch]
        ot.append_rows([[name, "Mike", email] for name, email in chunk])
        print(f"  appended {min(i + batch, len(rows))}/{len(rows)}")
        time.sleep(1)  # be gentle with rate limits

    print("done.")


if __name__ == "__main__":
    main()
