#!/usr/bin/env python3
"""Finalize remaining Meetup drafts: plain URLs + organizer placeholders in MongoDB."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from volunteer_campaign import _db  # noqa: E402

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
    return ORGANIZER_PLACEHOLDER.sub(first_name, MD_LINK.sub(r"\2", copy))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--export-md", action="store_true")
    args = parser.parse_args()
    for channel_id, first_name in FIRST_NAMES.items():
        item = _db.channel(channel_id)
        if not item:
            print(f"⚠ {channel_id} not found")
            continue
        old = (item.get("copy") or {}).get("text", "")
        new = clean(old, first_name)
        _db.set_copy(channel_id, new)
        if args.export_md:
            _db.export_md(_db.channel(channel_id))
        print(f"✓ {channel_id:<24} cleaned")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
