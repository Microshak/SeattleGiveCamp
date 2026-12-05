#!/usr/bin/env python3
"""Strip the signature footer from the remaining Meetup drafts in MongoDB."""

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
    for index, line in enumerate(lines):
        if SIGNOFF.match(line.strip()):
            return "\n".join(lines[:index]).rstrip()
    return copy


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--export-md", action="store_true")
    args = parser.parse_args()
    for channel_id in REMAINING:
        item = _db.channel(channel_id)
        if not item:
            print(f"⚠ {channel_id} not found")
            continue
        old = (item.get("copy") or {}).get("text", "")
        new = strip_footer(old)
        _db.set_copy(channel_id, new)
        if args.export_md:
            _db.export_md(_db.channel(channel_id))
        print(f"✓ {channel_id:<24} footer stripped ({len(old)} -> {len(new)} chars)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
