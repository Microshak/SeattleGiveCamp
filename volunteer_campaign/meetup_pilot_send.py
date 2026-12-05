#!/usr/bin/env python3
"""Compose (NOT send) the pilot Meetup DM from MongoDB copy."""

from __future__ import annotations

import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from volunteer_campaign import _db  # noqa: E402

CDP = "http://127.0.0.1:9222"
CHANNEL = "meetup-newtech"


def get_copy() -> str:
    item = _db.channel(CHANNEL)
    if not item:
        raise SystemExit(f"{CHANNEL} not found in MongoDB")
    return (item.get("copy") or {}).get("text", "")


def plain_text(copy: str) -> str:
    return re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\2", copy).strip()


def main() -> None:
    copy = plain_text(get_copy())
    print(f"message length: {len(copy)} chars\n")
    print("--- message to compose ---")
    print(copy)
    print("-------------------------")

    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(CDP)
        page = browser.contexts[0].pages[1]
        page.bring_to_front()
        page.wait_for_timeout(1500)
        textarea = page.locator("textarea:visible").first
        textarea.fill(copy)
        page.wait_for_timeout(1000)
        print(f"\n✓ filled textarea ({len(textarea.input_value())} chars). Recipient tab: {page.url}")
        print("Composed. NOT sent — review the Chrome window and approve before sending.")


if __name__ == "__main__":
    main()
