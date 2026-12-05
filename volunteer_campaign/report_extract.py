#!/usr/bin/env python3
"""
report_extract.py — pull campaign data and emit report_data.js for report.html.

Reads:
  - GMailer group sheets (contact + sent counts per audience)
  - Volunteer Channels registry (channel campaign statuses)
  - GiveButter volunteer export (signups-by-date)
  - the volunteer signup target
Writes: report_data.js  (window.REPORT_DATA = {...})
"""

import csv
import json
import re
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from sgc.db import get_db  # noqa: E402
from volunteer_campaign import _db  # noqa: E402

TARGET = 100
GB_CSV = REPO / "GMailer" / "data" / "total 2026 volunteers.full_export.csv"
CHARITIES_ID = "1R9abQ2pbaiypiI3tnsqcdT05F4kk9p79hmaVC9meRGA"
ALUMNI_ID = "14ydq_hhb1zivbkfWn4koSA5CwGlLpPmKNsqB51ITk8A"
COLLEGE_ID = "16zH7bcmosd1dCum3_kiojb4ovOfr9NjcBfmNsDH7-dk"
CHANNELS_ID = "1z0Xck2Ux51zLFzfAj7BAtKVYVAX_s67lCXKeIl9p5Hk"
GROUPS_ID = "15VaS7JSNN8p8eOI98eBPShnQHVWA4cB4lc-xuX1ZiO4"
VOLUNTEERS_ID = "1N-O4aNEIrv2louiTeEOaSEkGiKGOcxezONqDzLBdU3c"

# (audience, collection, sheet_id, source tab, tracking tab)
GROUPS = [
    ("Nonprofits", "organizations", CHARITIES_ID, "Filtered Charities", "Outreach Tracking"),
    ("Alumni", "people", ALUMNI_ID, "Alumn", "Tracking"),
    ("College", "organizations", COLLEGE_ID, "College", "Tracking"),
    ("University career centers", "organizations", CHANNELS_ID, "University Career Centers", "University Tracking"),
    ("Student Groups", "organizations", GROUPS_ID, "Group", "Tracking"),
    ("Volunteers", "people", VOLUNTEERS_ID, "Volunteer", "Tracking"),
]


def _legacy_rows(collection: str, sheet_id: str, tab: str) -> int:
    pipeline = [
        {"$unwind": "$legacy"},
        {"$match": {"legacy.sheet_id": sheet_id, "legacy.tab": tab}},
        {"$group": {"_id": "$legacy.row"}},
        {"$count": "rows"},
    ]
    result = list(get_db()[collection].aggregate(pipeline, allowDiskUse=True))
    return result[0]["rows"] if result else 0


def email_counts():
    out = []
    for name, collection, sheet_id, source_tab, tracking_tab in GROUPS:
        try:
            out.append(
                {
                    "group": name,
                    "contacts": _legacy_rows(collection, sheet_id, source_tab),
                    "sent": _legacy_rows("outreach", sheet_id, tracking_tab),
                }
            )
        except Exception as exc:  # pragma: no cover - report should still render
            out.append({"group": name, "contacts": 0, "sent": 0, "error": str(exc)[:60]})
    return out


def channel_status():
    rows = _db.channel_list()
    by_status = Counter(((row.get("status") or "") or "new") for row in rows)
    return {
        "total": len(rows),
        "by_status": dict(by_status),
        "channels": [
            {
                "name": row.get("name", ""),
                "platform": row.get("platform", ""),
                "status": (row.get("status") or "") or "new",
                "target": row.get("target_url", ""),
            }
            for row in rows
        ],
    }


def signups_by_date():
    # Dedupe by email (case-insensitive), keeping each address's EARLIEST
    # signup date so the time series doesn't double-count repeat signups.
    per_email = {}       # email -> earliest date
    no_email = Counter()  # rows without an email can't be deduped
    if GB_CSV.exists():
        with open(GB_CSV, newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                d = r.get("Date (UTC)", "") or ""
                m = re.match(r"(\d{4}-\d{2}-\d{2})", d)
                if not m:
                    continue
                day = m.group(1)
                email = (r.get("Email") or "").strip().lower()
                if email:
                    if email not in per_email or day < per_email[email]:
                        per_email[email] = day
                else:
                    no_email[day] += 1
    days = Counter(per_email.values()) + no_email
    if not days:
        return []
    keys = sorted(days)
    cur = date.fromisoformat(keys[0])
    end = date.fromisoformat(keys[-1])
    series = []
    while cur <= end:
        series.append({"date": cur.isoformat(), "count": days.get(cur.isoformat(), 0)})
        cur += timedelta(days=1)
    return series


def ticket_types():
    """Count unique volunteers (by email) per ticket type; earliest row wins."""
    per_email = {}        # email -> (date, type)
    no_email = Counter()  # rows without an email can't be deduped
    if GB_CSV.exists():
        with open(GB_CSV, newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                d = r.get("Date (UTC)", "") or ""
                m = re.match(r"(\d{4}-\d{2}-\d{2})", d)
                if not m:
                    continue
                day = m.group(1)
                t = (r.get("Ticket Type") or "").strip() or "Unknown"
                email = (r.get("Email") or "").strip().lower()
                if email:
                    cur = per_email.get(email)
                    if cur is None or day < cur[0]:
                        per_email[email] = (day, t)
                else:
                    no_email[t] += 1
    counts = Counter(t for _, t in per_email.values()) + no_email
    return [{"type": k, "count": v} for k, v in sorted(counts.items(), key=lambda kv: -kv[1])]


def main():
    signups = signups_by_date()
    data = {
        "campaign": {
            "name": "Seattle GiveCamp 2026",
            "url": "https://seattlegivecamp.org",
            "target": TARGET,
            "signups": sum(x["count"] for x in signups),
        },
        "email": email_counts(),
        "channels": channel_status(),
        "signups": signups,
        "ticket_types": ticket_types(),
    }
    out = ROOT / "report_data.js"
    out.write_text("window.REPORT_DATA = " + json.dumps(data, indent=2) + ";\n")
    print("wrote", out)
    print("campaign:", data["campaign"])
    print("email:", [(e["group"], e["contacts"], e["sent"]) for e in data["email"]])
    print("channels:", data["channels"].get("by_status"))
    print("signups total:", len(signups), "points,", data["campaign"]["signups"], "signups")


if __name__ == "__main__":
    main()
