#!/usr/bin/env python3
"""Finalize remaining Meetup drafts: plain URLs + fill any organizer placeholder."""

import os
import re
from pathlib import Path

import gspread
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env")

SHEET_URL = os.getenv("GOOGLE_SHEET_URL", "")
TAB_NAME = os.getenv("VOLUNTEER_CHANNELS_TAB", "Volunteer Channels")
SERVICE_ACCOUNT_FILE = PROJECT_ROOT / "../GMailer/seattlegivecamp-1373-0bf9a18afc34.json"
OUTREACH_DIR = PROJECT_ROOT / "outreach"

FIRST_NAMES = {
    "meetup-seattlejs": "Andre",
    "meetup-seattlepython": "Maria",
    "meetup-gdgseattle": "Margaret",
    "meetup-seattledevops": "Dave",
    "meetup-aws-azure-ug": "Rob",
}

MD_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
ORGANIZER_PLACEHOLDER = re.compile(r"\[[^\]]*[Oo]rganizer[^\]]*\]")


def clean(copy: str, first_name: str) -> str:
    copy = MD_LINK.sub(r"\2", copy)
    copy = ORGANIZER_PLACEHOLDER.sub(first_name, copy)
    return copy


def main() -> None:
    gc = gspread.service_account(filename=str(SERVICE_ACCOUNT_FILE.resolve()))
    sh = gc.open_by_url(SHEET_URL)
    ws = sh.worksheet(TAB_NAME)
    values = ws.get_all_values()

    for channel_id, first_name in FIRST_NAMES.items():
        row_idx = next((i for i, r in enumerate(values) if r and r[0] == channel_id), None)
        if row_idx is None:
            print(f"⚠ {channel_id} not found")
            continue
        old = values[row_idx][5] if len(values[row_idx]) > 5 else ""
        new = clean(old, first_name)
        ws.update_cell(row_idx + 1, 6, new)

        f = OUTREACH_DIR / f"{channel_id}.md"
        if f.exists():
            head = f.read_text().split("---")[0].rstrip()
            f.write_text(f"{head}\n\n---\n\n{new}\n")
        print(f"✓ {channel_id:<24} cleaned")


if __name__ == "__main__":
    main()
