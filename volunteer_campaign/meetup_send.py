#!/usr/bin/env python3
"""Meetup Phase C — send the (already-edited) pilot DM to Brett Greene."""

import os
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
OUTREACH_DIR = PROJECT_ROOT / "outreach"


def save_edited(msg: str) -> None:
    gc = gspread.service_account(filename=str(SERVICE_ACCOUNT_FILE.resolve()))
    sh = gc.open_by_url(SHEET_URL)
    ws = sh.worksheet(TAB_NAME)
    values = ws.get_all_values()
    for i, r in enumerate(values):
        if r and r[0] == CHANNEL:
            ws.update_cell(i + 1, 6, msg)  # copy column
            ws.update_cell(i + 1, 8, "sent")  # status column
            break
    out = OUTREACH_DIR / f"{CHANNEL}.md"
    if out.exists():
        # Replace the body after the '---' separator with the edited message.
        head = out.read_text().split("---")[0].rstrip()
        out.write_text(f"{head}\n\n---\n\n{msg}\n")
    print("saved edited message to sheet (status=sent) + file")


def main() -> None:
    with sync_playwright() as p:
        b = p.chromium.connect_over_cdp(CDP)
        page = b.contexts[0].pages[1]
        page.bring_to_front()
        page.wait_for_timeout(500)

        ta = page.locator("textarea:visible").first
        msg = ta.input_value()
        print(f"message to send: {len(msg)} chars")
        if not msg.strip():
            raise SystemExit("textarea is empty — nothing to send")

        send_btn = page.locator('button[aria-label="Send a message..."]:visible').first
        send_btn.click()
        page.wait_for_timeout(4000)

        # Verify: textarea cleared and the message body is now in the thread.
        after = ta.input_value()
        body = page.evaluate("() => document.body ? document.body.innerText : ''")
        sent = ("share our volunteer signup link" in body) or ("Thank you for considering" in body)
        print(f"textarea after send: {len(after)} chars (should be 0)")
        print(f"message visible in thread: {sent}")
        print("SENT." if sent and not after.strip() else "CHECK MANUALLY")

        save_edited(msg)


if __name__ == "__main__":
    main()
