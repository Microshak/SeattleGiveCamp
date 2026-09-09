#!/usr/bin/env python3
"""Meetup Phase C — compose (NOT send) the pilot DM to Brett Greene."""

import os
import re
from pathlib import Path

import gspread
from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env")

SHEET_URL = os.getenv("GOOGLE_SHEET_URL", "")
TAB_NAME = os.getenv("VOLUNTEER_CHANNELS_TAB", "Volunteer Channels")
SERVICE_ACCOUNT_FILE = PROJECT_ROOT / "../GMailer/seattlegivecamp-1373-0bf9a18afc34.json"
CDP = "http://127.0.0.1:9222"
CHANNEL = "meetup-newtech"


def get_copy() -> str:
    gc = gspread.service_account(filename=str(SERVICE_ACCOUNT_FILE.resolve()))
    sh = gc.open_by_url(SHEET_URL)
    ws = sh.worksheet(TAB_NAME)
    for r in ws.get_all_values():
        if r and r[0] == CHANNEL:
            return r[5]  # copy column
    raise SystemExit(f"{CHANNEL} not found in sheet")


def plain_text(copy: str) -> str:
    # Convert markdown links [x](url) -> url (Meetup messages are plain text).
    return re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\2", copy).strip()


def main() -> None:
    copy = plain_text(get_copy())
    print(f"message length: {len(copy)} chars\n")
    print("--- message to compose ---")
    print(copy)
    print("-------------------------")

    with sync_playwright() as p:
        b = p.chromium.connect_over_cdp(CDP)
        ctx = b.contexts[0]
        page = ctx.pages[1]  # the messages tab
        page.bring_to_front()
        page.wait_for_timeout(1500)
        ta = page.locator("textarea:visible").first
        ta.fill(copy)
        page.wait_for_timeout(1000)
        filled = ta.input_value()
        print(f"\n✓ filled textarea ({len(filled)} chars). Recipient tab: {page.url}")
        print("Composed. NOT sent — review the Chrome window and approve before sending.")


if __name__ == "__main__":
    main()
