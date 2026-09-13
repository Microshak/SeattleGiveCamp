#!/usr/bin/env python3
"""Contact-email resolution, fast + safe pass (PRD §5.6).

For every firm in registry.csv with no email: MX-check the website domain and,
if mail is accepted, propose `info@<domain>` as a CANDIDATE (email_status =
"mx-candidate"). Firms without MX stay "unresolved". This is NOT full
resolution (no contact-page scraping / SMTP RCPT verify yet) — candidates must
be confirmed before any send.
"""
import csv
import os
import sys

import dns.resolver

HERE = os.path.dirname(os.path.abspath(__file__))
REGISTRY = os.path.join(HERE, "data", "registry.csv")


def norm_domain(url):
    from urllib.parse import urlparse
    import re
    if not url:
        return ""
    return re.sub(r"^www\.", "", urlparse(url).netloc.lower())


def mx_ok(domain):
    try:
        return bool(dns.resolver.resolve(domain, "MX"))
    except Exception:
        return False


def resolve():
    rows = list(csv.DictReader(open(REGISTRY, newline="")))
    resolved = 0
    for r in rows:
        if r["email"]:
            continue
        domain = norm_domain(r["website"])
        if domain and mx_ok(domain):
            r["email"] = "info@" + domain
            r["email_status"] = "mx-candidate"
            resolved += 1
        else:
            r["email_status"] = "unresolved"
    with open(REGISTRY, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    print(f"mx-candidates: {resolved} / {len(rows)}")
    return rows


if __name__ == "__main__":
    resolve()
