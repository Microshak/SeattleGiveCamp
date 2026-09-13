#!/usr/bin/env python3
"""Clutch.co scraper — PRD docs/prds/8-consulting-company-outreach.md §5.1.

Uses REAL Chrome with a PERSISTENT profile (chrome-devtools-mcp style), so
Cloudflare sees a warm, cookied browser instead of a cold session. Handles the
"verify you are human" challenge: waits for auto-pass, clicks the turnstile
checkbox when present, and retries before giving up on a category.

Output: Consulting/data/clutch_raw.csv (appends across runs; dedupes by name).
"""
import csv
import os
import random
import re
import sys
from urllib.parse import parse_qs, unquote, urlparse

from browser import launch_human_chrome, stop

BASE = "https://clutch.co"
CATEGORIES = [
    "it-services/seattle",
    "it-services/cloud/seattle",
    "it-services/cybersecurity/seattle",
    "it-services/managed-it-services/seattle",
    "it-services/it-strategy-consulting/seattle",
    "it-services/custom-software-development/seattle",
    "web-developers/seattle",
]
MAX_PAGES = 20
PROFILE_DIR = os.path.expanduser("~/.cache/sgc-clutch-profile")
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
OUT_CSV = os.path.join(OUT_DIR, "clutch_raw.csv")
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")


def real_url(href):
    """Resolve Clutch's r.clutch.co/redirect wrapper to the actual site URL."""
    if not href:
        return ""
    if "r.clutch.co/redirect" in href or "clutch.co" in href:
        u = parse_qs(urlparse(href).query).get("u", [""])[0]
        if u:
            return unquote(u).split("&")[0]
    if href.startswith("http") and "clutch.co" not in href:
        return href
    return ""


def extract_rows(page, category):
    return page.evaluate(
        """(cat) => {
        const rows = [];
        for (const a of document.querySelectorAll('a[data-link_text="Visit Website Button"]')) {
            const t = (a.getAttribute('title') || '').trim();
            const m = t.match(/^Visit (.+?) Website$/);
            const name = m ? m[1].trim() : '';
            let card = a.closest('.provider-row, .directory-list-item, [class*="provider"]');
            if (!card) card = a.parentElement;
            const prof = card ? card.querySelector('a[href*="/profile/"]') : null;
            rows.push({name, href: a.href || '', profile: prof ? prof.getAttribute('href') : ''});
        }
        return rows.map(r => ({...r, category: cat}));
        }""",
        category,
    )


def click_turnstile(page):
    """Cloudflare turnstile sometimes needs one real click on the checkbox."""
    try:
        for f in page.frames:
            if "challenges.cloudflare.com" not in (f.url or ""):
                continue
            box = f.locator("input[type='checkbox'], .ctp-checkbox-label")
            if box.count():
                box.first.click(timeout=5000)
                return True
    except Exception:
        pass
    return False


def wait_for_content(page, url, log):
    """Load a URL; survive the Cloudflare gap (auto-pass or one checkbox click)."""
    try:
        page.goto(url, timeout=60000, wait_until="domcontentloaded")
    except Exception as e:
        log.write(f"  goto error {url}: {type(e).__name__}\n")
    for attempt in range(7):  # up to ~70 s of patience
        title = page.title() or ""
        if "Just a moment" not in title:
            try:
                page.wait_for_selector('a[data-link_text="Visit Website Button"]', timeout=10000)
                return True
            except Exception:
                return True  # page loaded but no cards (404 / empty)
        if attempt == 2:
            click_turnstile(page)
        log.write(f"  cf wait #{attempt + 1} on {url}\n")
        page.wait_for_timeout(10000)
    return False


def load_seen(path):
    seen = {}
    if os.path.exists(path):
        with open(path, newline="") as f:
            for row in csv.DictReader(f):
                seen[row.get("company", "").lower().strip()] = True
    return seen


def scrape(categories, max_pages=MAX_PAGES):
    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(PROFILE_DIR, exist_ok=True)
    header = ["company", "website", "clutch_url", "category", "page"]
    seen = load_seen(OUT_CSV)
    failed = []
    new_file = not os.path.exists(OUT_CSV)
    with open(OUT_CSV, "a", newline="") as f, open(
        os.path.join(OUT_DIR, "clutch_scrape.log"), "a"
    ) as log:
        w = csv.writer(f)
        if new_file:
            w.writerow(header)
        browser, page, proc = launch_human_chrome(PROFILE_DIR)
        for cat in categories:
            log.write(f"== {cat}\n")
            log.flush()
            stale = 0
            for pageno in range(max_pages):
                url = f"{BASE}/{cat}" + (f"?page={pageno}" if pageno else "")
                if not wait_for_content(page, url, log):
                    failed.append(f"{cat} p{pageno} (cf/load)")
                    break
                rows = extract_rows(page, cat)
                fresh = 0
                for r in rows:
                    site = real_url(r["href"])
                    key = r["name"].lower().strip() or (urlparse(site).netloc if site else "")
                    if not key or key in seen:
                        continue
                    seen[key] = True
                    fresh += 1
                    w.writerow([r["name"], site, BASE + r["profile"] if r["profile"] else "", cat, pageno])
                f.flush()
                log.write(f"  page {pageno}: {len(rows)} cards, {fresh} new (total {len(seen)})\n")
                log.flush()
                if len(rows) == 0:
                    log.write(f"  empty page {pageno} -> category done\n")
                    break
                if fresh == 0:
                    stale += 1
                    if stale >= 3:
                        log.write(f"  3 stale pages in a row -> category done\n")
                        break
                else:
                    stale = 0
                nxt = page.locator('link[rel="next"], a[rel="next"]')
                if not nxt.count():
                    log.write(f"  no next link after page {pageno}\n")
                    break
                page.wait_for_timeout(random.randint(5000, 9000))
        stop(browser, proc)
    print(f"done: {len(seen)} unique firms -> {OUT_CSV}")
    if failed:
        print("failed loads:", failed)


if __name__ == "__main__":
    scrape(CATEGORIES if len(sys.argv) < 2 else sys.argv[1:])
