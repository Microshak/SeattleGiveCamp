#!/usr/bin/env python3
"""
Meetup Phase B — discover a group's organizer + contact path from the seeded,
logged-in Chrome (CDP on 127.0.0.1:9222).

Usage:
  python meetup_discover.py --query "new tech seattle"   # search results
  python meetup_discover.py --slug newtechseattle        # group page details
"""

import argparse
import json
import re

from playwright.sync_api import sync_playwright

CDP = "http://127.0.0.1:9222"

_GROUP_LINKS_JS = r"""
() => {
  const anchors = Array.from(document.querySelectorAll('a[href]'));
  return anchors
    .map(a => ({ t: (a.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 80), h: a.href }))
    .filter(x => x.h.includes('meetup.com'))
    .filter(x => !/(messages|notifications|help|login|signup|settings|account|privacy|terms|about|blog|api|apps|sitemap|careers|advertise)/.test(x.h));
}
"""

_GROUP_PAGE_JS = r"""
() => {
  const txt = document.body ? document.body.innerText : '';
  const anchors = Array.from(document.querySelectorAll('a[href]'));
  const memberLinks = anchors
    .map(a => ({ t: (a.textContent || a.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ').slice(0, 60), h: a.href }))
    .filter(x => x.h.includes('/members/'));
  const buttons = Array.from(document.querySelectorAll('button')).map(b => (b.textContent || '').trim()).filter(Boolean);
  const contactButtons = buttons.filter(b => /contact|message/i.test(b));
  const m = txt.match(/[Oo]rganized by[^\n]{0,100}/);
  const hosted = txt.match(/[Hh]osted by[^\n]{0,100}/);
  return {
    title: document.title,
    organizedBy: m ? m[0].trim() : null,
    hostedBy: hosted ? hosted[0].trim() : null,
    memberLinks: Array.from(new Map(memberLinks.map(x => [x.h, x])).values()).slice(0, 12),
    contactButtons: Array.from(new Set(contactButtons)).slice(0, 10),
  };
}
"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--slug")
    ap.add_argument("--query")
    args = ap.parse_args()

    with sync_playwright() as p:
        b = p.chromium.connect_over_cdp(CDP)
        page = b.contexts[0].pages[0]

        if args.query:
            q = re.sub(r"\s+", "%20", args.query.strip())
            page.goto(f"https://www.meetup.com/find/?keywords={q}",
                      wait_until="domcontentloaded", timeout=40000)
            page.wait_for_timeout(6000)
            print(f"SEARCH: {args.query}")
            for link in page.evaluate(_GROUP_LINKS_JS)[:25]:
                print(f"  {link['t']!r} -> {link['h']}")
            return

        if not args.slug:
            ap.error("provide --slug or --query")

        page.goto(f"https://www.meetup.com/{args.slug}/",
                  wait_until="domcontentloaded", timeout=40000)
        page.wait_for_timeout(6000)
        print(f"PAGE: {page.url} | {page.title()}")
        print(json.dumps(page.evaluate(_GROUP_PAGE_JS), indent=2))


if __name__ == "__main__":
    main()
