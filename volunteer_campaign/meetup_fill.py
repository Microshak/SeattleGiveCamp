#!/usr/bin/env python3
"""Record discovered Meetup organizer info in MongoDB and fill the name placeholder."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from volunteer_campaign import _db  # noqa: E402

MEETUP_MAPPING = {
    "meetup-newtech": ("newtechseattle", "Brett Greene", "Brett", "Brett Greene + 5 others"),
    "meetup-seattlejs": ("seattlejs", "Andre Wiggins", "Andre", "Andre Wiggins + 1 other"),
    "meetup-seattlepython": ("psppython", "Maria Mckinley", "Maria", "Maria Mckinley + 14 others"),
    "meetup-gdgseattle": ("gdg-seattle", "Margaret Maynard-Reid", "Margaret", "Margaret Maynard-Reid + 5 others"),
    "meetup-seattledevops": ("seattle-devops-meetup", "Dave Nash", "Dave", "Dave Nash + 2 others"),
    "meetup-aws-azure-ug": ("aws-seattle-officialevents", "Rob Koch", "Rob", "Rob Koch + 3 others"),
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--export-md", action="store_true")
    args = parser.parse_args()
    for channel_id, (slug, full_name, first_name, leaders) in MEETUP_MAPPING.items():
        item = _db.channel(channel_id)
        if not item:
            print(f"⚠ {channel_id} not found in channels")
            continue
        url = f"https://www.meetup.com/{slug}/"
        copy = (item.get("copy") or {}).get("text", "")
        new_copy = copy.replace("[Organizer's Name]", first_name)
        _db.set_copy(channel_id, new_copy)
        _db.update_fields(channel_id, target_url=url)
        _db.add_note(
            channel_id,
            f"Organizer: {full_name} ({leaders}). Contact: group 'Message' button. Reachable: yes.",
            by="mike",
        )
        if args.export_md:
            _db.export_md(_db.channel(channel_id))
        print(f"✓ {channel_id:<24} -> {full_name} | {url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
