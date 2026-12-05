#!/usr/bin/env python3
"""Record GiveButter Engage imports as outreach events (channel ``other``)."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from volunteer_campaign.nonprofit_engage import get_nonprofits  # noqa: E402

from sgc.repo import outreach  # noqa: E402


def main() -> None:
    info = get_nonprofits()
    rows = info["rows"]
    print(f"to track: {len(rows)}")
    written = 0
    for _name, email in rows:
        normalized = email.strip().lower()
        if not normalized:
            continue
        event_key = f"engage|{normalized}"
        outreach.log_event(
            {
                "event_key": event_key,
                "campaign_slug": "nonprofits-2026",
                "channel": "other",
                "status": "sent",
                "at": None,
                "actor": "mike",
                "recipient": {"email": email, "email_normalized": normalized},
                "org_kind": "nonprofit",
                "meta": {"note": "GiveButter Engage import"},
            }
        )
        written += 1
    print(f"recorded {written} GiveButter Engage event(s)")


if __name__ == "__main__":
    main()
