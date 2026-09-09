#!/usr/bin/env python3
"""
Meetup Phase B — record discovered organizer info in the sheet and fill the
[Organizer's Name] placeholder in the six Meetup drafts.
"""

import os
from pathlib import Path

import gspread
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env")

SHEET_URL = os.getenv("GOOGLE_SHEET_URL", "")
TAB_NAME = os.getenv("VOLUNTEER_CHANNELS_TAB", "Volunteer Channels")
SERVICE_ACCOUNT_FILE = PROJECT_ROOT / "../GMailer/seattlegivecamp-1373-0bf9a18afc34.json"
OUTREACH_DIR = PROJECT_ROOT / "outreach"

HEADERS = [
    "channel_id", "channel_name", "platform", "target_url",
    "tracked_link", "copy", "status", "posted_at", "notes", "clicks_signups",
]
COL = {name: i for i, name in enumerate(HEADERS)}

# channel_id -> (slug, primary organizer full name, first name, leaders note)
MEETUP_MAPPING = {
    "meetup-newtech": ("newtechseattle", "Brett Greene", "Brett", "Brett Greene + 5 others"),
    "meetup-seattlejs": ("seattlejs", "Andre Wiggins", "Andre", "Andre Wiggins + 1 other"),
    "meetup-seattlepython": ("psppython", "Maria Mckinley", "Maria", "Maria Mckinley + 14 others"),
    "meetup-gdgseattle": ("gdg-seattle", "Margaret Maynard-Reid", "Margaret", "Margaret Maynard-Reid + 5 others"),
    "meetup-seattledevops": ("seattle-devops-meetup", "Dave Nash", "Dave", "Dave Nash + 2 others"),
    "meetup-aws-azure-ug": ("aws-seattle-officialevents", "Rob Koch", "Rob", "Rob Koch + 3 others"),
}


def main() -> None:
    gc = gspread.service_account(filename=str(SERVICE_ACCOUNT_FILE.resolve()))
    sh = gc.open_by_url(SHEET_URL)
    ws = sh.worksheet(TAB_NAME)
    values = ws.get_all_values()

    for channel_id, (slug, full_name, first_name, leaders) in MEETUP_MAPPING.items():
        url = f"https://www.meetup.com/{slug}/"
        # Locate the row.
        row_idx = None
        for i, r in enumerate(values):
            if r and r[0] == channel_id:
                row_idx = i
                break
        if row_idx is None:
            print(f"⚠ {channel_id} not found in sheet")
            continue

        row = values[row_idx]
        sheet_row = row_idx + 1  # 1-based

        # Fill the placeholder in the copy (sheet + file).
        old_copy = row[COL["copy"]] if len(row) > COL["copy"] else ""
        new_copy = old_copy.replace("[Organizer's Name]", first_name)

        notes = f"Organizer: {full_name} ({leaders}). Contact: group 'Message' button. Reachable: yes."

        ws.update_cell(sheet_row, COL["target_url"] + 1, url)
        ws.update_cell(sheet_row, COL["copy"] + 1, new_copy)
        ws.update_cell(sheet_row, COL["notes"] + 1, notes)

        out_file = OUTREACH_DIR / f"{channel_id}.md"
        if out_file.exists():
            text = out_file.read_text()
            out_file.write_text(text.replace("[Organizer's Name]", first_name))

        print(f"✓ {channel_id:<24} -> {full_name} | {url}")

    print("Done.")


if __name__ == "__main__":
    main()
