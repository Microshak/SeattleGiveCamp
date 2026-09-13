#!/usr/bin/env python3
"""Normalize + dedupe consulting-firm sources into one registry (PRD §5.5).

Sources: Consulting/data/clutch_raw.csv, clutch_webdev_seed.csv, and
raw/managementconsulted.html. Outputs Consulting/data/registry.csv and writes
a "Consulting Companies" tab to the GMailer Google Sheet.
"""
import csv
import html
import os
import re
import sys
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
REGISTRY = os.path.join(DATA, "registry.csv")

COLUMNS = [
    "Name", "website", "email", "contact_name", "clutch_url", "dnb_url",
    "source", "services", "company_size", "city", "email_status",
    "send_status", "tracked_link", "notes",
]

TRACK = ("https://givebutter.com/WlAKAi?utm_source=consulting"
         "&utm_medium=email&utm_campaign=volunteer2026&utm_content=")

# Public-domain websites for the big consultancies Management Consulted lists
# without a direct link. Kept minimal and factual.
KNOWN_SITES = {
    "accenture": "https://www.accenture.com",
    "kpmg": "https://kpmg.com",
    "mckinsey": "https://www.mckinsey.com",
    "deloitte": "https://www.deloitte.com",
    "pwc": "https://www.pwc.com",
    "ey": "https://www.ey.com",
    "bain": "https://www.bain.com",
    "bcg": "https://www.bcg.com",
    "boston consulting group": "https://www.bcg.com",
    "oliver wyman": "https://www.oliverwyman.com",
    "ibm": "https://www.ibm.com",
    "slalom": "https://www.slalom.com",
}


def norm_domain(url):
    if not url:
        return ""
    netloc = urlparse(url).netloc.lower()
    return re.sub(r"^www\.", "", netloc)


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40]


def load_clutch():
    rows = []
    path = os.path.join(DATA, "clutch_raw.csv")
    if os.path.exists(path):
        with open(path, newline="") as f:
            for r in csv.DictReader(f):
                rows.append({
                    "company": r["company"],
                    "website": r["website"],
                    "clutch_url": r["clutch_url"],
                    "source": "clutch.co",
                    "services": r["category"],
                    "notes": "",
                })
    seed = os.path.join(DATA, "clutch_webdev_seed.csv")
    if os.path.exists(seed):
        with open(seed, newline="") as f:
            for r in csv.DictReader(f):
                rows.append({
                    "company": r["company"],
                    "website": r["website"],
                    "clutch_url": "",
                    "source": "clutch.co",
                    "services": r.get("category", "web-developers/seattle"),
                    "notes": "from debug.html snapshot",
                })
    return rows


def load_managementconsulted():
    rows = []
    path = os.path.join(DATA, "raw", "managementconsulted.html")
    if not os.path.exists(path):
        return rows
    src = open(path).read()
    # Top-10 list: <h4>N. <a href="/mc-url/">Name</a></h4>
    for m in re.finditer(r'<h4>\s*\d+\.\s*<a href="([^"]+)"[^>]*>([^<]+)</a>', src):
        name = html.unescape(m.group(2)).strip()
        rows.append({
            "company": name,
            "website": KNOWN_SITES.get(name.lower(), ""),
            "clutch_url": "",
            "source": "managementconsulted.com",
            "services": "management consulting",
            "notes": "",
        })
    # Boutique list: <p><strong><a href="EXTERNAL">Name</a></strong></p>
    for m in re.finditer(r'<strong><a href="(https?://[^"]+)"[^>]*>([^<]+)</a></strong>', src):
        url = m.group(1)
        if "managementconsulted.com" in url:
            continue
        name = html.unescape(m.group(2)).strip()
        rows.append({
            "company": name,
            "website": url,
            "clutch_url": "",
            "source": "managementconsulted.com",
            "services": "management consulting (boutique)",
            "notes": "",
        })
    return rows


def build():
    entries = load_clutch() + load_managementconsulted()
    merged, seen = [], {}
    for e in entries:
        key = norm_domain(e["website"]) or e["company"].lower().strip()
        if not key or key in seen:
            continue
        seen[key] = True
        merged.append(e)
    merged.sort(key=lambda x: x["company"].lower())

    with open(REGISTRY, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(COLUMNS)
        for e in merged:
            w.writerow([
                e["company"], e["website"], "", "", e["clutch_url"], "",
                e["source"], e["services"], "", "Seattle, WA",
                "unresolved", "", TRACK + slug(e["company"]), e["notes"],
            ])
    print(f"registry rows: {len(merged)} -> {REGISTRY}")
    return merged


def upload_to_sheet(merged):
    try:
        import dotenv
        import gspread
        from google.oauth2.service_account import Credentials
    except Exception as e:
        print("upload skipped:", type(e).__name__)
        return

    env = dotenv.dotenv_values(os.path.join(HERE, "..", "GMailer", ".env"))
    sheet_url = env.get("GOOGLE_SHEET_URL", "")
    acct = env.get("SERVICE_ACCOUNT_FILE", "")
    if not sheet_url or not acct:
        print("upload skipped: missing GOOGLE_SHEET_URL / SERVICE_ACCOUNT_FILE")
        return
    acct_path = acct if os.path.isabs(acct) else os.path.join(HERE, "..", "GMailer", acct)
    creds = Credentials.from_service_account_file(
        acct_path, scopes=["https://www.googleapis.com/auth/spreadsheets"]
    )
    gc = gspread.authorize(creds)
    sh = gc.open_by_url(sheet_url)
    try:
        ws = sh.worksheet("Consulting Companies")
    except Exception:
        ws = sh.add_worksheet("Consulting Companies", rows=1000, cols=len(COLUMNS))
    data = [COLUMNS] + [
        [e["company"], e["website"], "", "", e["clutch_url"], "",
         e["source"], e["services"], "", "Seattle, WA",
         "unresolved", "", TRACK + slug(e["company"]), e["notes"]]
        for e in merged
    ]
    ws.clear()
    # gspread in this venv: update(values, range_name, raw=True) — values FIRST.
    ws.update(data, "A1", raw=True)
    print(f"sheet 'Consulting Companies' updated with {len(merged)} rows")


if __name__ == "__main__":
    merged = build()
    if "--sheet" in sys.argv:
        upload_to_sheet(merged)
