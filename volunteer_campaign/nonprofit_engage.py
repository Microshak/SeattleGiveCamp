#!/usr/bin/env python3
"""Prepare the GiveButter Engage nonprofit import from MongoDB (PRD 27).

Recipients are ``organizations[kind=nonprofit]`` with a valid email, minus
addresses already emailed for ``nonprofits-2026``, minus GiveButter Engage
events already recorded (channel ``other``), minus suppressions and
``do_not_contact``.  The output CSV format is unchanged.
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(REPO_ROOT / "GMailer" / ".env", override=False)

from sgc.repo import campaigns, outreach  # noqa: E402
from sgc.repo.outreach import pending_recipients  # noqa: E402

CAMPAIGN = "nonprofits-2026"
FILTER = os.getenv("FILTER", "TRUE").strip().upper() != "FALSE"
OUTPUT_CSV = PROJECT_ROOT / "nonprofit_import.csv"


def get_nonprofits() -> dict:
    recipients = pending_recipients(
        CAMPAIGN, filter_mode="TRUE" if FILTER else "FALSE"
    )
    engage_emails = {
        (doc.get("recipient") or {}).get("email_normalized")
        for doc in outreach.events(CAMPAIGN, channel="other")
    }
    engage_emails.discard(None)
    final = [item for item in recipients if item["email_normalized"] not in engage_emails]
    return {
        "rows": [(item.get("name", ""), item["email"]) for item in final],
        "total_raw": len(recipients),
        "invalid_email": 0,
        "duplicates": 0,
        "already_contacted": 0,
        "filtered": 0,
        "engage_already": len(engage_emails),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="report only, no CSV")
    args = parser.parse_args()
    info = get_nonprofits()
    rows = info["rows"]
    print(f"Nonprofit recipients (MongoDB): {info['total_raw']}")
    print(f"  already imported to GiveButter Engage: {info['engage_already']}")
    print(f"  → to import: {len(rows)}")

    if args.dry_run:
        return
    with open(OUTPUT_CSV, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["Email Address", "Email Subscription Status", "Tags"])
        for _name, email in rows:
            writer.writerow([email, "true", "nonprofit-2026"])
    print(f"wrote {OUTPUT_CSV} ({len(rows)} rows)")
    if not campaigns.get_campaign(CAMPAIGN):
        print(f"warning: campaign {CAMPAIGN} is not seeded", file=sys.stderr)


if __name__ == "__main__":
    main()
