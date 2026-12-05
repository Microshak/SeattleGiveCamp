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
REPO_ROOT = os.path.dirname(HERE)
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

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


def push_to_mongo(merged):
    """Upsert consulting firms into MongoDB without ever blanking verified data."""
    from sgc.normalize import normalize_url, org_dedupe_key
    from sgc.repo import organizations, runs

    run_id = runs.start_run("consulting_normalize", {"rows": len(merged)})
    written = 0
    errors = 0
    try:
        for entry in merged:
            name = entry["company"].strip()
            if not name:
                continue
            website = normalize_url(entry.get("website", ""))
            domain = norm_domain(website)
            attributes = {
                "source": entry.get("source", ""),
                "services": entry.get("services", ""),
                "tracked_link": TRACK + slug(name),
                "clutch_url": entry.get("clutch_url", ""),
                "dnb_url": entry.get("dnb_url", ""),
                "company_size": entry.get("company_size", ""),
            }
            attributes = {key: value for key, value in attributes.items() if value}
            email = (entry.get("email") or "").strip()
            emails = []
            if email:
                emails.append(
                    {
                        "address": email,
                        "status": entry.get("email_status") or "unverified",
                        "source": "consulting-normalize",
                    }
                )
            try:
                org_id = organizations.upsert_org(
                    "consulting_firm",
                    name,
                    domain=domain,
                    city="Seattle, WA",
                    emails=emails,
                    attributes=attributes,
                )
                current = organizations.get_org(org_id) or {}
                if not (current.get("notes") or []) and entry.get("notes"):
                    organizations.add_note(org_id, entry["notes"], "normalize")
                written += 1
            except Exception as exc:  # noqa: BLE001 - one bad row must not abort the push
                errors += 1
                print(f"push failed for {name}: {exc}", file=sys.stderr)
        runs.finish_run(
            run_id, "ok" if not errors else "partial",
            {"read": len(merged), "written": written, "errors": errors},
        )
    except Exception as exc:
        runs.finish_run(run_id, "failed", {"written": written}, f"{type(exc).__name__}: {exc}")
        raise
    print(f"pushed {written} consulting firm(s) to MongoDB ({errors} error(s))")


if __name__ == "__main__":
    merged = build()
    if "--sheet" in sys.argv:
        print(
            "deprecated: --sheet would destructively rewrite a Google Sheet; "
            "use --push for MongoDB",
            file=sys.stderr,
        )
        sys.exit(2)
    if "--push" in sys.argv:
        push_to_mongo(merged)
