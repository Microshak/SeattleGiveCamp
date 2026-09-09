#!/usr/bin/env python3
"""Extract candidate Meetup group slugs from search results (event URLs)."""
import re
import sys

from playwright.sync_api import sync_playwright

SLUG_RE = re.compile(r"meetup\.com/([a-z0-9-]+)/events/")


def slugs_from_events(page):
    hrefs = page.evaluate(
        "() => Array.from(document.querySelectorAll('a[href]'))"
        ".map(a => a.href).filter(h => h.includes('/events/'))"
    )
    out, seen = [], set()
    for h in hrefs:
        m = SLUG_RE.search(h)
        if m and m.group(1) not in seen:
            seen.add(m.group(1))
            out.append(m.group(1))
    return out


with sync_playwright() as p:
    b = p.chromium.connect_over_cdp("http://127.0.0.1:9222")
    page = b.contexts[0].pages[0]
    for q in sys.argv[1:]:
        page.goto(
            "https://www.meetup.com/find/?keywords=" + q.replace(" ", "%20"),
            wait_until="domcontentloaded", timeout=40000,
        )
        page.wait_for_timeout(5000)
        print(f"{q!r}: {slugs_from_events(page)[:15]}")
