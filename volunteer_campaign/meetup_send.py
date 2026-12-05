#!/usr/bin/env python3
"""Send the already-edited pilot Meetup DM and record it in MongoDB."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from volunteer_campaign import _db  # noqa: E402

CDP = "http://127.0.0.1:9222"
CHANNEL = "meetup-newtech"


def save_edited(message: str) -> None:
    _db.set_copy(CHANNEL, message)
    _db.set_status(CHANNEL, "sent", posted_at=_db.now(), note="edited pilot message sent")
    _db.add_note(CHANNEL, "Edited message sent via meetup_send.py", by="mike")
    print("saved edited message to MongoDB (status=sent)")


def main() -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(CDP)
        page = browser.contexts[0].pages[1]
        page.bring_to_front()
        page.wait_for_timeout(500)
        textarea = page.locator("textarea:visible").first
        message = textarea.input_value()
        print(f"message to send: {len(message)} chars")
        if not message.strip():
            raise SystemExit("textarea is empty — nothing to send")
        page.locator('button[aria-label="Send a message..."]:visible').first.click()
        page.wait_for_timeout(4000)
        after = textarea.input_value()
        body = page.evaluate("() => document.body ? document.body.innerText : ''")
        sent = ("share our volunteer signup link" in body) or ("Thank you for considering" in body)
        print(f"textarea after send: {len(after)} chars (should be 0)")
        print(f"message visible in thread: {sent}")
        print("SENT." if sent and not after.strip() else "CHECK MANUALLY")
        save_edited(message)


if __name__ == "__main__":
    main()
