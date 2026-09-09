#!/usr/bin/env python3
"""Strip the signature footer from the remaining Meetup drafts (chat-style)."""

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

# The five remaining Meetup channels (pilot meetup-newtech already sent).
REMAINING = [
    "meetup-seattlejs",
    "meetup-seattlepython",
    "meetup-gdgseattle",
    "meetup-seattledevops",
    "meetup-aws-azure-ug",
]

SIGNOFF = re.compile(
    r"^(Best regards|Best|Warm regards|Sincerely|Regards|Cheers|Thanks|Thank you),?$",
    re.IGNORECASE,
)


def strip_footer(copy: str) -> str:
    lines = copy.split("\n")
    for i, line in enumerate(lines):
        if SIGNOFF.match(line.strip()):
            return "\n".join(lines[:i]).rstrip()
    return copy


def main() -> None:
    gc = gspread.service_account(filename=str(SERVICE_ACCOUNT_FILE.resolve()))
    sh = gc.open_by_url(SHEET_URL)
    ws = sh.worksheet(TAB_NAME)
    values = ws.get_all_values()

    for channel_id in REMAINING:
        row_idx = next((i for i, r in enumerate(values) if r and r[0] == channel_id), None)
        if row_idx is None:
            print(f"⚠ {channel_id} not found")
            continue
        row = values[row_idx]
        old = row[5] if len(row) > 5 else ""
        new = strip_footer(old)
        ws.update_cell(row_idx + 1, 6, new)

        f = OUTREACH_DIR / f"{channel_id}.md"
        if f.exists():
            head = f.read_text().split("---")[0].rstrip()
            f.write_text(f"{head}\n\n---\n\n{new}\n")
        print(f"✓ {channel_id:<24} footer stripped ({len(old)} -> {len(new)} chars)")


if __name__ == "__main__":
    main()
