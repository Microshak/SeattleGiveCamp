#!/usr/bin/env python3
"""Verify candidate emails by finding each firm's OWN published address.

SMTP port 25 is blocked on this machine, so we can't do RCPT probes. Instead we
fetch each firm's homepage + common contact pages and extract published emails
(mailto: links or plain text). An address a company publishes itself is real and
deliverable — higher confidence than a guessed info@domain.

Outcome per firm:
  email_status = "verified-published"  (found on their own site)
  email_status = "unconfirmed"         (no published email; keep mx-candidate, form-only)

Outputs: rewrites Consulting/data/registry.csv and updates the matching
``organizations[kind=consulting_firm]`` email status in MongoDB.
"""
import csv
import os
import re
import sys
import warnings
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse

import requests
import urllib3

warnings.filterwarnings("ignore")
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)
REGISTRY = os.path.join(HERE, "data", "registry.csv")
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"}

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
# image/asset filename extensions that the regex can mistake for a TLD
IMAGE_TLDS = {"png", "jpg", "jpeg", "gif", "webp", "svg", "ico", "css", "js",
              "woff", "woff2", "pdf", "zip", "xml"}
# domains that are placeholders / infrastructure, never a real contact address
JUNK = (
    "example.com", "sentry.io", "wixpress.com", "sentry-next.wixpress.com",
    "yoursite.com", "yourdomain.com", "wordpress.org", "automattic.com",
    "sentry-cdn.com", "schema.org", "godaddy.com", "secureserver.net",
    "1and1.com", "siteground.com", "kinsta.com", "wpengine.com",
    "googleusercontent.com", "gstatic.com", "facebook.com", "instagram.com",
    "twitter.com", "linkedin.com", "gravatar.com", "cloudflare.com",
    "akamaized.net", "amazonaws.com", "s3.amazonaws.com", "github.io",
    "github.com", "youtube.com", "pinterest.com", "tiktok.com", "x.com",
    "123-reg.co.uk", "namecheap.com", "dreamhost.com", "hostinger.com",
)


def norm_domain(url):
    if not url:
        return ""
    return re.sub(r"^www\.", "", urlparse(url).netloc.lower())


def emails_in(page_html, site_domain):
    found = []
    for e in EMAIL_RE.findall(page_html):
        e = e.lower().strip(".")
        dom = e.split("@")[1]
        tld = dom.rsplit(".", 1)[-1]
        if tld in IMAGE_TLDS or any(j in dom for j in JUNK):
            continue
        found.append(e)
    # prefer own-domain, then gmail/outlook, then anything else
    own = [e for e in found if e.split("@")[1] == site_domain]
    if own:
        return own
    return found


def check_firm(row):
    site = row["website"] or ""
    domain = norm_domain(site)
    if not domain:
        row["email_status"] = "unverified"
        row["notes"] = (row["notes"] + " | no website").strip(" |")
        return row
    paths = ["", "/contact", "/contact-us", "/about", "/about-us"]
    base = site.rstrip("/")
    candidates = []
    for p in paths:
        url = base + p
        try:
            r = requests.get(url, headers=UA, timeout=12, verify=False)
            if r.status_code == 200:
                candidates += emails_in(r.text, domain)
        except Exception:
            pass
    # de-dup preserving order
    seen, uniq = set(), []
    for e in candidates:
        if e not in seen:
            seen.add(e)
            uniq.append(e)
    if uniq:
        row["email"] = uniq[0]
        row["email_status"] = "verified-published"
        row["notes"] = (row["notes"] + " | published emails: " + ", ".join(uniq[:3])).strip(" |")
    else:
        # keep the mx-candidate but mark it unconfirmed (form-only site)
        row["email_status"] = "unconfirmed"
        row["notes"] = (row["notes"] + " | no published email found").strip(" |")
    return row


def main():
    rows = list(csv.DictReader(open(REGISTRY, newline="")))
    results = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(check_firm, r): i for i, r in enumerate(rows)}
        done = 0
        for fut in as_completed(futs):
            i = futs[fut]
            rows[i] = fut.result()
            done += 1
            if done % 25 == 0:
                print(f"  {done}/{len(rows)}")
    with open(REGISTRY, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    from collections import Counter
    print("status counts:", dict(Counter(r["email_status"] for r in rows)))
    update_mongo(rows)
    return rows


def update_mongo(rows):
    """Push the verified statuses into MongoDB; never deletes or blanks a firm."""
    from sgc.normalize import normalize_email
    from sgc.repo import organizations, runs

    run_id = runs.start_run("consulting_normalize", {"step": "verify_emails", "rows": len(rows)})
    updated = 0
    errors = 0
    try:
        for row in rows:
            email = normalize_email(row.get("email", ""))
            status = row.get("email_status") or "unverified"
            if status not in ("verified-published", "unconfirmed", "invalid", "unverified"):
                status = "unverified"
            domain = norm_domain(row.get("website", ""))
            try:
                org = None
                if email:
                    from sgc.db import get_db

                    org = get_db()["organizations"].find_one(
                        {"emails.address_normalized": email}, {"_id": 1}
                    )
                if org is None and domain:
                    org = organizations.find_org_by_domain(domain)
                if org is not None and email:
                    organizations.set_email_status(org["_id"], email, status)
                    updated += 1
                elif domain:
                    organizations.upsert_org(
                        "consulting_firm",
                        row.get("company", ""),
                        domain=domain,
                        city="Seattle, WA",
                        emails=(
                            [{"address": email, "status": status, "source": "verify_emails"}]
                            if email
                            else []
                        ),
                        attributes={"email_status": status},
                    )
                    updated += 1
            except Exception as exc:  # noqa: BLE001
                errors += 1
                print(f"mongo update failed for {row.get('company')}: {exc}", file=sys.stderr)
        runs.finish_run(run_id, "ok" if not errors else "partial",
                        {"read": len(rows), "written": updated, "errors": errors})
        print(f"mongo email statuses updated: {updated} ({errors} error(s))")
    except Exception as exc:
        runs.finish_run(run_id, "failed", {"written": updated}, f"{type(exc).__name__}: {exc}")
        raise


if __name__ == "__main__":
    main()
