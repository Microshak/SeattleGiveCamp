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
import os
import re
import time
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import gspread
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
load_dotenv(ROOT / ".env")

SERVICE_ACCOUNT = REPO / "GMailer" / "seattlegivecamp-1373-0bf9a18afc34.json"
SHEET_URL = os.getenv("GOOGLE_SHEET_URL", "").strip()
CHANNELS_TAB = "Volunteer Channels"
TARGET = 251
GB_CSV = REPO / "GMailer" / "data" / "total 2026 volunteers.full_export.csv"

# audience | sheet URL | source worksheet | tracking worksheet
GROUPS = [
    ("Nonprofits", "https://docs.google.com/spreadsheets/d/1R9abQ2pbaiypiI3tnsqcdT05F4kk9p79hmaVC9meRGA/edit", "Filtered Charities", "Outreach Tracking"),
    ("Alumni", "https://docs.google.com/spreadsheets/d/14ydq_hhb1zivbkfWn4koSA5CwGlLpPmKNsqB51ITk8A/edit", "Alumn", "Tracking"),
    ("College", "https://docs.google.com/spreadsheets/d/16zH7bcmosd1dCum3_kiojb4ovOfr9NjcBfmNsDH7-dk/edit", "College", "Tracking"),
    ("Student Groups", "https://docs.google.com/spreadsheets/d/15VaS7JSNN8p8eOI98eBPShnQHVWA4cB4lc-xuX1ZiO4/edit", "Group", "Tracking"),
    ("Volunteers", "https://docs.google.com/spreadsheets/d/1N-O4aNEIrv2louiTeEOaSEkGiKGOcxezONqDzLBdU3c/edit", "Volunteer", "Tracking"),
]


def _retry(fn, attempts=3):
    """Retry a Google-Sheets call on transient 5xx errors."""
    for i in range(attempts):
        try:
            return fn()
        except Exception as e:
            if i == attempts - 1:
                raise
            time.sleep(2)


def _sheet_counts(sh, src, trk):
    return (len(sh.worksheet(src).get_all_values()) - 1,
            len(sh.worksheet(trk).get_all_values()) - 1)


def email_counts(gc):
    out = []
    for name, url, src, trk in GROUPS:
        try:
            sh = _retry(lambda u=url: gc.open_by_url(u))
            contacts, sent = _retry(lambda: _sheet_counts(sh, src, trk))
            out.append({"group": name, "contacts": contacts, "sent": sent})
        except Exception as e:
            out.append({"group": name, "contacts": 0, "sent": 0, "error": str(e)[:60]})
    return out


def channel_status(gc):
    try:
        sh = _retry(lambda: gc.open_by_url(SHEET_URL))
        vals = _retry(lambda: sh.worksheet(CHANNELS_TAB).get_all_values())
        rows = [r for r in vals[1:] if r and r[0]]
        by_status = Counter((r[6] if len(r) > 6 else "") or "new" for r in rows)
        return {
            "total": len(rows),
            "by_status": dict(by_status),
            "channels": [
                {
                    "name": r[1] if len(r) > 1 else "",
                    "platform": r[2] if len(r) > 2 else "",
                    "status": (r[6] if len(r) > 6 else "") or "new",
                    "target": r[3] if len(r) > 3 else "",
                }
                for r in rows
            ],
        }
    except Exception as e:
        return {"total": 0, "by_status": {}, "channels": [], "error": str(e)[:80]}


def signups_by_date():
    days = Counter()
    if GB_CSV.exists():
        with open(GB_CSV, newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                d = r.get("Date (UTC)", "") or ""
                m = re.match(r"(\d{4}-\d{2}-\d{2})", d)
                if m:
                    days[m.group(1)] += 1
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


def main():
    gc = gspread.service_account(filename=str(SERVICE_ACCOUNT))
    signups = signups_by_date()
    data = {
        "campaign": {
            "name": "Seattle GiveCamp 2026",
            "url": "https://seattlegivecamp.org",
            "target": TARGET,
            "signups": sum(x["count"] for x in signups),
        },
        "email": email_counts(gc),
        "channels": channel_status(gc),
        "signups": signups,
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
