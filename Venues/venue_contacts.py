#!/usr/bin/env python3
"""Venue contact discovery for Seattle GiveCamp 2026 (PRD #22).

Sheet-first pipeline: an INPUT tab lists the places whose contacts we still
need, an OUTPUT tab is the call/email sheet the GMailer expects.

  1. pull       -> read the `Venue Sources` tab (bootstrap it from the seed CSV
                   if the tab doesn't exist yet)
  2. scrape     -> fetch rental/facilities/contact pages; extract phone + email
                   (+ optional local-LLM fallback); write status back per row
  3. normalize  -> merge into the sheet-shaped registry (Venues/data/venues.csv)
  4. push       -> write the `Venues` output tab (+ `Venue Tracking`) and update
                   the `Venue Sources` statuses

Then Mike calls the phone rows and GMailer emails the email-only rows; the
outcome is recorded in the `Venues` tab (call_status / send_status), which `push`
preserves on the next run.

Usage:
  python venue_contacts.py all                 # pull -> scrape -> normalize -> push
  python venue_contacts.py pull                # just refresh the input list
  python venue_contacts.py scrape --limit 10   # smoke test
  python venue_contacts.py scrape --llm --rescan
  python venue_contacts.py push
  python venue_contacts.py all --local         # no Google Sheets (use local CSVs)
"""

import argparse
import base64
import csv
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, unquote, urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sgc.normalize import normalize_domain, normalize_email, org_dedupe_key, to_int
from sgc.repo._util import utcnow

DATA = HERE / "data"
SEED = DATA / "venues_seed.csv"
SOURCES = DATA / "sources.csv"        # local cache of the input tab
CONTACTS = DATA / "venues_contacts.csv"  # raw scrape evidence
REGISTRY = DATA / "venues.csv"        # sheet-shaped output
CALL_LIST_CSV = DATA / "call_list.csv"
CALL_LIST_MD = HERE / "call_list.md"

# Many venue sites (WAFs) reject anything that doesn't look like a normal
# browser. Override with VENUE_USER_AGENT if you prefer an identifying UA.
UA = os.getenv(
    "VENUE_USER_AGENT",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/151.0.0.0 Safari/537.36",
).strip()
HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

# Facilities/rental pages first (the best number for our use case), generic
# pages after, homepage last. The run stops at the first page that yields a
# contact, so ordering matters.
PRIORITY_PATHS = [
    "/venue-rental", "/venue-rentals", "/rentals", "/event-space",
    "/event-rentals", "/room-rental", "/rooms", "/facilities",
    "/events", "/contact", "/contact-us", "/about", "/about-us",
]
DEFAULT_MAX_PAGES = 8

# Official sites we already know (seed convenience only — aggregators never used).
KNOWN_SITES = {
    "el centro de la raza": "https://www.elcentrodelaraza.org",
    "digipen institute of technology": "https://www.digipen.edu",
    "uw bothell": "https://www.uwb.edu",
    "cascadia college": "https://www.cascadia.edu",
    "bellevue college": "https://www.bellevuecollege.edu",
    "lake washington institute of technology": "https://www.lwtech.edu",
    "university of washington (seattle)": "https://www.washington.edu",
    "seattle university": "https://www.seattleu.edu",
    "seattle pacific university": "https://www.spu.edu",
    "north seattle college": "https://www.northseattle.edu",
    "seattle central college": "https://www.seattlecentral.edu",
    "renton technical college": "https://www.rtc.edu",
    "green river college": "https://www.greenriver.edu",
    "highline college": "https://www.highline.edu",
    "filipino community center": "https://www.filcom.org",
    "japanese cultural & community center of washington": "https://www.jcccw.org",
    "museum of flight": "https://www.museumofflight.org",
    "seattle central library": "https://www.spl.org",
    "king county library system - bellevue": "https://www.kcls.org",
    "king county library system - redmond": "https://www.kcls.org",
    "seattle center": "https://www.seattlecenter.com",
    "meydenbauer center": "https://www.meydenbauer.com",
}

SHEET_HEADERS = [
    "Name", "category", "address", "city", "website", "phone", "phone_raw",
    "phone_alt", "phone_label", "department", "contact_name", "contact_title",
    "Email", "email_alt", "email_status", "phone_status", "priority",
    "best_time", "call_status", "call_outcome", "call_date", "send_status",
    "tracked_link", "source_url", "notes",
]

# Columns Mike owns once the sheet is live. `push` never overwrites these.
HUMAN_COLS = ["best_time", "call_status", "call_outcome", "call_date", "send_status"]

# status: new | found | no_contacts | blocked | error | skipped
SOURCE_HEADERS = [
    "Name", "website", "category", "city", "priority", "notes",
    "status", "found", "phone", "email", "last_run", "source_url",
    "url_status", "url_source", "url_candidates",
]
SOURCE_STATUSES = ["new", "found", "no_contacts", "blocked", "error", "skipped"]
# url_status: matched | review | not_found
URL_STATUSES = ["matched", "review", "not_found"]

# Never treat these as a venue's official site (they're directories/social).
AGGREGATOR_HINTS = (
    "yelp.", "facebook.", "instagram.", "twitter.", "x.com", "linkedin.", "youtube.",
    "tripadvisor.", "mapquest.", "eventective.", "peerspace.", "tagvenue.", "venues.",
    "weddingwire.", "zola.", "theknot.", "thumbtack.", "yellowpages.", "bizapedia.",
    "opencorporates.", "indeed.", "glassdoor.", "mapcarta.", "foursquare.", "opentable.",
    "zillow.", "loopnet.", "chamberofcommerce.", "manta.", "dnb.com", "w3.org",
    "wikipedia.org", "wikimedia.org", "tiktok.", "pinterest.", "eventbrite.",
    "meetup.com", "tock.", "exploretock.", "seattletimes.", "google.", "bing.",
    "square.site", "wixsite.com", "business.site", "godaddysites.com",
    "squarespace.com", "weebly", "webflow.io", "wordpress.com", "blogspot.",
)

# Generic words that don't help identify a venue's own domain.
NAME_STOPWORDS = {
    "the", "and", "of", "inc", "llc", "co", "company", "seattle", "bellevue",
    "redmond", "kirkland", "renton", "auburn", "issaquah", "bothell", "washington",
    "wa", "center", "centre", "hall", "club", "school", "college", "university",
    "institute", "event", "space", "venue", "room", "rental", "meeting", "campus",
    "conference", "park", "parks", "community", "system", "county", "king",
}

# Raw scrape output (keys produced by scrape_one).
CONTACT_HEADERS = [
    "name", "category", "city", "website", "phone", "phone_raw", "phone_alt",
    "phone_label", "contact_name", "contact_title", "department", "email",
    "email_alt", "email_status", "phone_status", "priority", "best_time",
    "call_status", "call_outcome", "call_date", "send_status", "tracked_link",
    "source_url", "notes",
]

TRACK = ("https://givebutter.com/WlAKAi?utm_source=venue"
         "&utm_medium=email&utm_campaign=volunteer2026&utm_content=")

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

# Cached LLM availability (None = untested). Prevents a 60s stall per page when
# the local llm-server isn't running.
_LLM_READY = None
PHONE_RE = re.compile(
    r"(?:\+?1[\s.\-]?)?(?:\(\d{3}\)|\d{3})[\s.\-]?\d{3}[\s.\-]?\d{4}\b"
)
BAD_EMAIL_HINT = re.compile(r"\.(png|jpe?g|gif|webp|svg|css|js)$", re.I)


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:40]


def norm_domain(url):
    if not url:
        return ""
    netloc = urlparse(url).netloc.lower()
    return re.sub(r"^www\.", "", netloc)


def norm_phone(raw):
    """Return +1XXXXXXXXXX or None."""
    if not raw:
        return None
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) != 10:
        return None
    if digits[0] in "01":  # not a valid NANP area code start
        return None
    return "+1" + digits


def _phone(raw, status="new", source="import", label=None):
    e164 = norm_phone(raw)
    if not e164:
        return None
    item = {"e164": e164, "raw": (raw or "").strip(), "status": status, "source": source}
    if label:
        item["label"] = label
    return item


def _email(address, status="unverified", source="import", label=None):
    normalized = normalize_email(address)
    if not normalized:
        return None
    item = {
        "address": (address or "").strip() or normalized,
        "address_normalized": normalized,
        "status": status or "unverified",
        "source": source,
    }
    if label:
        item["label"] = label
    return item


def clean_emails(found):
    out = []
    for e in found:
        e = unquote(e or "").strip().strip(".,;:").lower()
        if not EMAIL_RE.fullmatch(e):   # drops %20 / whitespace / junk artifacts
            continue
        if BAD_EMAIL_HINT.search(e):
            continue
        if "@2x" in e:
            continue
        if e not in out:
            out.append(e)
    return out


def fetch(url, session, timeout=20):
    try:
        r = session.get(url, headers=HEADERS, timeout=timeout, allow_redirects=True)
        if r.status_code == 200 and "text/html" in r.headers.get("Content-Type", ""):
            return r.text
    except requests.RequestException:
        return None
    return None


def robots_check(base, session, cache):
    """Return (RobotFileParser|None, crawl_delay). 4xx/absent robots => allow."""
    parsed = urlparse(base)
    root = f"{parsed.scheme}://{parsed.netloc}"
    if root in cache:
        return cache[root]
    rp, crawl = None, 0.0
    try:
        r = session.get(root + "/robots.txt", headers=HEADERS, timeout=10)
        # 404/403/unreadable robots.txt is treated as "no rules published".
        if r.status_code == 200 and r.text.strip():
            rp = RobotFileParser()
            rp.parse(r.text.splitlines())
            m = re.search(r"(?im)^\s*crawl-delay:\s*([0-9.]+)", r.text)
            if m:
                crawl = float(m.group(1))
    except requests.RequestException:
        rp = None
    cache[root] = (rp, crawl)
    return rp, crawl


def allowed(url, session, cache, ignore=False):
    if ignore:
        return True
    rp, _ = robots_check(url, session, cache)
    return True if rp is None else rp.can_fetch(UA, url)


def pretty_phone(phone):
    d = re.sub(r"\D", "", phone or "")
    if len(d) == 11:
        d = d[1:]
    return f"({d[0:3]}) {d[3:6]}-{d[6:]}" if len(d) == 10 else (phone or "")


def label_from_url(url):
    u = (url or "").lower()
    if "venue" in u or "rental" in u or "event-space" in u:
        return "Venue rentals"
    if "event" in u:
        return "Events"
    if "facilit" in u:
        return "Facilities"
    if "contact" in u:
        return "Main contact"
    return "Main"


def llm_extract(text):
    """Ask the local LLM to pull contacts out of page text. Never invents values."""
    global _LLM_READY
    if _LLM_READY is False:      # already failed once — don't retry per page
        return None
    try:
        # llm-server is retired to archive/llm-server-2026-12-08; this import is
        # kept as the pointer, and fails into the regex-only path as intended.
        sys.path.insert(0, str(REPO_ROOT / "llm-server"))
        from llm_server import ensure_llm_server  # noqa: WPS433
        if _LLM_READY is None:
            _LLM_READY = bool(ensure_llm_server())
            if not _LLM_READY:
                print("    [llm] server unavailable — regex only")
        if not _LLM_READY:
            return None
        from openai import OpenAI
        client = OpenAI(
            base_url=os.getenv("LLM_BASE_URL", "http://localhost:8080/v1").strip(),
            api_key="not-needed",
        )
        model = os.getenv("LLM_MODEL", "local-model").strip() or "local-model"
        prompt = (
            "Extract contact details from the page text below.\n"
            "Return ONLY JSON: {\"phones\":[{\"number\":\"\",\"label\":\"\","
            "\"department\":\"\"}],\"emails\":[{\"email\":\"\",\"label\":\"\"}],"
            "\"contacts\":[{\"name\":\"\",\"title\":\"\",\"department\":\"\"}]}\n"
            "IMPORTANT: only copy values that appear verbatim in the text. "
            "Never construct or guess a phone number or address. "
            "Prefer numbers/emails labelled for events, facilities, or room rentals. "
            "If nothing is present, return empty arrays.\n\n"
            f"PAGE TEXT:\n{text[:12000]}"
        )
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
            max_tokens=600,
        )
        raw = (resp.choices[0].message.content or "").strip()
        start, end = raw.find("{"), raw.rfind("}")
        if start == -1 or end == -1:
            return None
        return json.loads(raw[start:end + 1])
    except Exception as exc:  # pragma: no cover - best effort
        print(f"    [llm] skipped: {exc}")
        return None


# --------------------------------------------------------------------------- #
# Google Sheets
# --------------------------------------------------------------------------- #
def _venue_orgs():
    from sgc.db import get_db

    return list(
        get_db()["organizations"]
        .find({"kind": "venue"})
        .sort([("pipeline.priority", 1), ("name_normalized", 1)])
    )


def _notes_text(org):
    return " | ".join(note.get("text", "") for note in org.get("notes", []) if note.get("text"))


def _source_row(org):
    attrs = org.get("attributes") or {}
    discovery = attrs.get("discovery") or {}
    venue = attrs.get("venue") or {}
    phones = org.get("phones") or []
    emails = org.get("emails") or []
    return {
        "Name": org.get("name", ""),
        "website": org.get("website", ""),
        "category": venue.get("category", ""),
        "city": (org.get("address") or {}).get("city", ""),
        "priority": str(venue.get("priority") or (org.get("pipeline") or {}).get("priority") or ""),
        "notes": _notes_text(org),
        "status": discovery.get("status", ""),
        "found": discovery.get("found", ""),
        "phone": (phones[0].get("raw") or phones[0].get("e164", "")) if phones else "",
        "email": emails[0].get("address", "") if emails else "",
        "last_run": discovery.get("last_run", ""),
        "source_url": discovery.get("source_url", ""),
        "url_status": discovery.get("url_status", ""),
        "url_source": discovery.get("url_source", ""),
        "url_candidates": discovery.get("url_candidates", ""),
    }


def _phone_status(raw):
    value = (raw or "").strip()
    if value in ("verified", "bad"):
        return value, "manual"
    if value in ("regex", "llm", "search-snippet"):
        return "new", value
    return "new", "import"


def _registry_row(org):
    attrs = org.get("attributes") or {}
    venue = attrs.get("venue") or {}
    discovery = attrs.get("discovery") or {}
    phones = org.get("phones") or []
    emails = org.get("emails") or []
    pipeline = org.get("pipeline") or {}
    primary_phone = phones[0] if phones else {}
    alt_phone = phones[1] if len(phones) > 1 else {}
    primary_email = emails[0] if emails else {}
    alt_email = emails[1] if len(emails) > 1 else {}
    row = {key: "" for key in SHEET_HEADERS}
    row.update(
        {
            "Name": org.get("name", ""),
            "category": venue.get("category", ""),
            "address": venue.get("address", ""),
            "city": (org.get("address") or {}).get("city", ""),
            "website": org.get("website", ""),
            "phone": primary_phone.get("e164", ""),
            "phone_raw": primary_phone.get("raw", ""),
            "phone_alt": venue.get("phone_alt", "") or alt_phone.get("e164", ""),
            "phone_label": primary_phone.get("label", ""),
            "department": venue.get("department", ""),
            "contact_name": venue.get("contact_name", ""),
            "contact_title": venue.get("contact_title", ""),
            "Email": primary_email.get("address", ""),
            "email_alt": venue.get("email_alt", "") or alt_email.get("address", ""),
            "email_status": primary_email.get("status", ""),
            "phone_status": primary_phone.get("source", "import") if primary_phone.get("status") == "new" else primary_phone.get("status", ""),
            "priority": venue.get("priority") or pipeline.get("priority") or "",
            "best_time": pipeline.get("best_time", ""),
            "call_status": pipeline.get("stage", ""),
            "tracked_link": venue.get("tracked_link", ""),
            "source_url": venue.get("source_url") or discovery.get("source_url", ""),
            "notes": _notes_text(org),
        }
    )
    return row


def export_sources():
    rows = [_source_row(org) for org in _venue_orgs()]
    save_sources(rows)
    print(f"export: {len(rows)} venue source row(s) -> {SOURCES}")
    return rows


def export_registry():
    rows = [_registry_row(org) for org in _venue_orgs()]
    with REGISTRY.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=SHEET_HEADERS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"export: {len(rows)} venue row(s) -> {REGISTRY}")
    return rows


def export_all():
    export_sources()
    return export_registry()


def read_seed():
    return list(csv.DictReader(SEED.open(newline="", encoding="utf-8")))


def seed_to_source(r):
    """Map a venues_seed.csv row to an INPUT-sheet row."""
    name = r.get("name", "")
    site = (r.get("website") or "").strip()
    if not site:
        site = KNOWN_SITES.get(name.strip().lower(), "")
    return {
        "Name": name,
        "website": site,
        "category": r.get("category", ""),
        "city": r.get("city", ""),
        "priority": r.get("priority", "3"),
        "notes": r.get("notes", ""),
        "status": "new" if site else "skipped",
        "found": "",
        "phone": "",
        "email": "",
        "last_run": "",
        "source_url": "",
        "url_status": "" if site else "not_found",
        "url_source": "",
        "url_candidates": "",
    }


def save_sources(rows):
    with SOURCES.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=SOURCE_HEADERS)
        w.writeheader()
        for r in rows:
            w.writerow({h: r.get(h, "") for h in SOURCE_HEADERS})


def load_sources(prefer_sheet=None):
    """Venue sources are exported from MongoDB; local CSV is only a cache."""
    try:
        rows = export_sources()
    except Exception as exc:
        if not SOURCES.exists():
            raise
        print(f"export: MongoDB unavailable ({type(exc).__name__}: {exc}); using {SOURCES.name}")
        return list(csv.DictReader(SOURCES.open(newline="", encoding="utf-8")))
    return rows


# --------------------------------------------------------------------------- #
# URL resolution (find a venue's official site)
# --------------------------------------------------------------------------- #
def _is_aggregator(url):
    low = (url or "").lower()
    return any(h in low for h in AGGREGATOR_HINTS)


def _unwrap_bing(href):
    """Bing wraps results in /ck/a?...&u=a1<base64url>. Decode to the real URL."""
    if "bing.com/ck/a" not in href:
        return href if href.startswith("http") else ""
    u = (parse_qs(urlparse(href).query).get("u") or [""])[0]
    if not u.startswith("a1"):
        return ""
    b64 = u[2:]
    b64 += "=" * (-len(b64) % 4)
    try:
        return base64.urlsafe_b64decode(b64).decode("utf-8", "ignore")
    except Exception:
        return ""


def _searxng_search(query, session, count=10):
    """Local SearXNG instance (primary backend).

    Requires `json` in `search.formats` (see Venues/searxng/core-config/settings.yml).
    Start it with: make -C Venues/searxng up  (or docker compose up -d).
    """
    base = (os.getenv("SEARXNG_URL") or "http://localhost:8888").strip().rstrip("/")
    try:
        r = session.get(f"{base}/search", params={"q": query, "format": "json"},
                        headers={"User-Agent": UA}, timeout=30)
        if r.status_code != 200:
            return []
        out = [x.get("url", "") for x in r.json().get("results", [])]
    except Exception:
        return []
    return list(dict.fromkeys(u for u in out if u.startswith("http")))[:count]


def _bing_search(query, session, count=10):
    r = session.get("https://www.bing.com/search", params={"q": query},
                    headers=HEADERS, timeout=20)
    if r.status_code != 200:
        return []
    soup = BeautifulSoup(r.text, "html.parser")
    out = []
    for a in soup.select("li.b_algo h2 a, #b_results h2 a"):
        href = _unwrap_bing(a.get("href", ""))
        if href.startswith("http"):
            out.append(href)
    return list(dict.fromkeys(out))


def _brave_search(query, session, count=8):
    """Brave Search API if BRAVE_API_KEY is set (free tier), else its HTML page.

    The HTML endpoint rate-limits hard (HTTP 429) after a few queries, so this is
    a fallback only.
    """
    key = (os.getenv("BRAVE_API_KEY") or "").strip()
    if key:
        r = session.get(
            "https://api.search.brave.com/res/v1/web/search",
            params={"q": query, "count": count},
            headers={**HEADERS, "Accept": "application/json",
                     "X-Subscription-Token": key},
            timeout=20,
        )
        r.raise_for_status()
        return [w.get("url", "") for w in (r.json().get("web", {}) or {}).get("results", [])]
    r = session.get("https://search.brave.com/search", params={"q": query},
                    headers=HEADERS, timeout=20)
    if r.status_code != 200:
        return []
    soup = BeautifulSoup(r.text, "html.parser")
    out = []
    for a in soup.select("a[href]"):
        href = a.get("href", "")
        if href.startswith("http") and "brave.com" not in href:
            out.append(href.split("#")[0])
    return list(dict.fromkeys(out))


def _mojeek_search(query, session, count=10):
    r = session.get("https://www.mojeek.com/search", params={"q": query},
                    headers=HEADERS, timeout=20)
    if r.status_code != 200:
        return []
    soup = BeautifulSoup(r.text, "html.parser")
    return [a["href"] for a in soup.select("a.ob, h2 a")
            if a.get("href", "").startswith("http")]


def web_search(query, session, count=10):
    """Search the web, trying engines in order. Returns (urls, engine_name)."""
    for name, fn in (("searxng", _searxng_search), ("bing", _bing_search),
                     ("brave", _brave_search), ("mojeek", _mojeek_search)):
        try:
            res = fn(query, session, count)
        except Exception:
            res = []
        if res:
            return res, name
    return [], ""


def nominatim_lookup(query, session):
    """OpenStreetMap Nominatim — free, official API. Often has a website tag."""
    try:
        r = session.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": query, "format": "jsonv2", "extratags": 1, "limit": 3},
            headers={"User-Agent": UA}, timeout=20,
        )
        for x in r.json():
            et = x.get("extratags") or {}
            w = et.get("website") or et.get("contact:website")
            if w:
                return w
    except Exception:
        return None
    return None


def name_tokens(name):
    toks = re.findall(r"[a-z0-9]+", (name or "").lower())
    return [t for t in toks if t not in NAME_STOPWORDS and (len(t) > 2 or t.isdigit())]


def slug_name(name):
    return re.sub(r"[^a-z0-9]+", "", (name or "").lower())


def domain_core(url):
    """'https://www.block41.com/faq' -> 'block41'"""
    return norm_domain(url).split(".")[0].replace("-", "")


def token_hits(name, text):
    toks = name_tokens(name)
    low = (text or "").lower()
    return sum(1 for t in toks if t in low)


def slug_matches(name, url, reachable=True, hits=0):
    """True when the domain really looks like THIS venue.

    An exact slug match always wins. A containment match (e.g.
    stjames-cathedral.org for "St. James Cathedral Hall") only counts when the
    domain core is >= 8 chars AND the fetched page mentions >= 2 of the venue's
    name words — that's what stops "Lakeside School" matching lakeside.com or
    "Langston Hughes ..." matching langston.edu.
    """
    s, core = slug_name(name), domain_core(url)
    if not s or not core:
        return False
    if core == s:
        return True
    return reachable and hits >= 2 and len(core) >= 8 and s.startswith(core)


def score_candidate(url, name, city, title="", text=""):
    """Higher = more likely the real site. Domain match is the strongest signal."""
    dom = norm_domain(url)
    toks = name_tokens(name)
    score = sum(2 for t in toks if t in dom)
    hay = f"{title} {text}".lower()
    score += min(sum(1 for t in toks if t in hay), 3)
    if city and city.lower() in hay:
        score += 1
    return score


def validate_candidate(url, name, city, session):
    """Fetch the candidate; return (base_url, score, reachable, name_word_hits).

    The domain is scored even if the page can't be fetched (many venues 403 a
    non-browser client) — but those are only accepted as `review`, not `matched`.
    """
    parsed = urlparse(url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    html = fetch(base, session) or fetch(url, session)
    if not html:
        return base, score_candidate(base, name, city), False, 0
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(" ") if soup.title else ""
    text = soup.get_text(" ", strip=True)[:5000]
    return (base, score_candidate(base, name, city, title, text), True,
            token_hits(name, f"{title} {text}"))


def step_resolve_urls(limit=None, only=None, delay=1.5, rescan=False):
    """Fill `website` for rows that don't have one, then write the input tab back.

    `rescan` also retries rows currently flagged `review`.
    """
    sources = load_sources()
    todo = [r for r in sources
            if not (r.get("website") or "").strip()
            or (rescan and (r.get("url_status") or "") == "review")]
    if only:
        todo = [r for r in todo if only.lower() in (r.get("Name") or "").lower()]
    if limit:
        todo = todo[:limit]
    if not todo:
        print("resolve-urls: every row already has a website")
        return

    session = requests.Session()
    found = review = missing = 0
    for i, r in enumerate(todo, 1):
        name = (r.get("Name") or "").strip()
        city = (r.get("city") or "").strip()
        print(f"[{i}/{len(todo)}] {name}")

        candidates, engine = [], ""
        for query in (f"{name} {city} WA official site",
                      f"{name} {city} website"):
            hits, engine = web_search(query, session)
            candidates = [c for c in hits if not _is_aggregator(c)]
            if len(candidates) >= 3:
                break
        osm = nominatim_lookup(f"{name} {city}".strip(), session)
        if osm and not _is_aggregator(osm):
            candidates.append(osm)

        # dedupe by domain, keep order
        seen_dom, uniq = set(), []
        for c in candidates:
            d = norm_domain(c)
            if d and d not in seen_dom:
                seen_dom.add(d)
                uniq.append(c)

        # Auto-accept only a confident match; anything else goes to `review` for
        # Mike to pick (a wrong URL is worse than a blank one).
        toks = name_tokens(name)
        pref = [c for c in uniq if any(t in norm_domain(c) for t in toks)] or uniq
        matched_url, matched_src = "", ""
        for cand in pref[:5]:
            base, _score, reachable, hits = validate_candidate(cand, name, city, session)
            if base and slug_matches(name, base, reachable, hits):
                matched_url = base
                matched_src = "nominatim" if osm and base in osm else (engine or "search")
                break
            time.sleep(0.3)

        if matched_url:
            r["website"] = matched_url
            r["url_source"] = matched_src
            r["url_status"] = "matched"
            r["url_candidates"] = ""
            if (r.get("status") or "") in ("", "skipped"):
                r["status"] = "new"
            found += 1
            print(f"    -> {matched_url}  (matched, {matched_src})")
        elif uniq:
            r["url_status"] = "review"
            r["url_candidates"] = " ; ".join(uniq[:3])
            review += 1
            print(f"    -> needs review: {uniq[0]}")
        else:
            r["url_status"] = "not_found"
            missing += 1
            print("    -> not found (needs manual lookup)")
        time.sleep(delay)

    save_sources(sources)
    push_sources_to_mongo(sources)
    print(f"resolve-urls: {found} matched, {review} need review, {missing} not found "
          f"(of {len(todo)})")


def step_pull():
    """Deprecated alias for the Mongo -> CSV export."""
    print("pull: deprecated — exporting Mongo -> CSV instead (use `export`)")
    rows = export_all()
    todo = sum(1 for r in rows if (r.get("status") or "new") in ("", "new", "error"))
    print(f"pull: {len(rows)} venues | {todo} need contacts")


# --------------------------------------------------------------------------- #
# steps
# --------------------------------------------------------------------------- #


def scrape_one(row, session, use_llm, delay, robots_cache,
               max_pages=DEFAULT_MAX_PAGES, ignore_robots=False):
    site = row["website"].rstrip("/")
    pages = [urljoin(site + "/", p.lstrip("/")) for p in PRIORITY_PATHS[:max_pages]]
    pages.append(site)  # homepage last (usually the most generic number)

    phones, emails, labels, contacts, source, via = [], [], [], [], "", "regex"
    skipped, failed = 0, 0
    for url in pages:
        _, crawl = robots_check(url, session, robots_cache)
        if not allowed(url, session, robots_cache, ignore_robots):
            skipped += 1
            continue
        html = fetch(url, session)
        if not html:
            failed += 1
            continue

        soup = BeautifulSoup(html, "html.parser")
        raw_emails = [a.get("href", "").replace("mailto:", "").split("?")[0]
                      for a in soup.select('a[href^="mailto:"]')]
        raw_emails += EMAIL_RE.findall(soup.get_text(" "))
        raw_phones = PHONE_RE.findall(soup.get_text(" "))
        raw_phones += [a["href"].replace("tel:", "") for a in soup.select('a[href^="tel:"]')]

        good_phones = [p for p in (norm_phone(x) for x in raw_phones) if p]
        good_emails = clean_emails(raw_emails)
        page_labels, page_via = [], "regex"

        if not (good_phones or good_emails) and use_llm:
            data = llm_extract(soup.get_text(" ", strip=True)) or {}
            page_via = "llm"
            for item in data.get("phones", []):
                p = norm_phone(item.get("number", ""))
                if p:
                    good_phones.append(p)
                    page_labels.append(item.get("label", ""))
            good_emails += clean_emails([e.get("email", "") for e in data.get("emails", [])])
            contacts += [c for c in data.get("contacts", []) if c.get("name")]

        if good_phones or good_emails:
            phones, emails, source, via = good_phones, good_emails, url, page_via
            labels = page_labels or [label_from_url(url)]
            break
        time.sleep(max(delay, crawl))

    contact = contacts[0] if contacts else {}
    note = row.get("notes", "")
    if not (phones or emails) and skipped:
        note = (note + " [robots.txt disallows crawling — look up manually]").strip()
    elif not (phones or emails) and failed:
        note = (note + " [site blocked the automated fetch — verify manually]").strip()
    return {
        "name": row["name"],
        "category": row.get("category", ""),
        "city": row.get("city", ""),
        "website": site,
        "phone": phones[0] if phones else "",
        "phone_raw": pretty_phone(phones[0]) if phones else "",
        "phone_alt": phones[1] if len(phones) > 1 else "",
        "phone_label": labels[0] if labels else "",
        "contact_name": contact.get("name", ""),
        "contact_title": contact.get("title", ""),
        "department": contact.get("department", ""),
        "email": emails[0] if emails else "",
        "email_alt": emails[1] if len(emails) > 1 else "",
        "email_status": "mx-candidate" if emails else "unresolved",
        "phone_status": via if phones else "",
        "priority": row.get("priority", "3"),
        "best_time": "",
        "call_status": "new" if phones else "",
        "call_outcome": "",
        "call_date": "",
        "send_status": "",
        "tracked_link": "",
        "source_url": source,
        "notes": note,
    }


def _write_contacts(results):
    """Merge fresh results into the raw evidence file (never drop earlier runs)."""
    merged = {}
    if CONTACTS.exists():
        for c in csv.DictReader(CONTACTS.open(newline="", encoding="utf-8")):
            merged[c.get("name", "")] = c
    merged.update(results)
    with CONTACTS.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CONTACT_HEADERS, extrasaction="ignore")
        w.writeheader()
        for c in merged.values():
            w.writerow(c)
    return merged


def step_scrape(limit=None, use_llm=False, delay=1.0, only=None,
                max_pages=DEFAULT_MAX_PAGES, ignore_robots=False, rescan=False):
    sources = load_sources()

    todo = []
    for r in sources:
        status = (r.get("status") or "new").strip().lower()
        if not (r.get("website") or "").strip():
            r["status"] = "skipped"
            continue
        if not rescan and status not in ("", "new", "error"):
            continue  # already found / checked; use --rescan to retry
        todo.append(r)
    if only:
        todo = [r for r in todo if only.lower() in (r.get("Name") or "").lower()]
    if limit:
        todo = todo[:limit]

    if not todo:
        print("scrape: nothing to do (all rows have a status; use --rescan to retry)")
        save_sources(sources)
        return

    session, robots_cache = requests.Session(), {}
    results = {}
    counts = {}
    for i, r in enumerate(todo, 1):
        name = (r.get("Name") or "").strip() or norm_domain(r.get("website", ""))
        print(f"[{i}/{len(todo)}] {name}")
        row = {
            "name": name,
            "category": r.get("category", ""),
            "city": r.get("city", ""),
            "priority": r.get("priority", "3"),
            "notes": r.get("notes", ""),
            "website": r["website"].strip(),
        }
        try:
            out = scrape_one(row, session, use_llm, delay, robots_cache,
                             max_pages, ignore_robots)
        except Exception as exc:  # keep going; record the failure
            r["status"] = "error"
            r["last_run"] = time.strftime("%Y-%m-%d %H:%M")
            counts["error"] = counts.get("error", 0) + 1
            print(f"    error: {type(exc).__name__}: {exc}")
            continue

        results[name] = out
        got = [k for k, v in (("phone", out["phone"]), ("email", out["email"])) if v]
        if got:
            r["status"] = "found"
        elif "robots.txt disallows" in out["notes"] or "blocked the automated fetch" in out["notes"]:
            r["status"] = "blocked"
        else:
            r["status"] = "no_contacts"
        r["found"] = "+".join(got)
        r["phone"] = out["phone"]
        r["email"] = out["email"]
        r["source_url"] = out["source_url"]
        r["last_run"] = time.strftime("%Y-%m-%d %H:%M")
        counts[r["status"]] = counts.get(r["status"], 0) + 1
        if i % 10 == 0:                       # checkpoint long runs
            save_sources(sources)
            _write_contacts(results)
            print(f"    [checkpoint] {i}/{len(todo)} saved")
        time.sleep(delay)

    save_sources(sources)
    merged = _write_contacts(results)

    with_phone = sum(1 for c in merged.values() if c.get("phone"))
    with_email = sum(1 for c in merged.values() if c.get("email"))
    summary = ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
    print(f"scrape: {len(results)} scraped ({summary}) | total {len(merged)} rows, "
          f"{with_phone} phones, {with_email} emails")


def step_normalize():
    sources = load_sources()
    contacts = {}
    if CONTACTS.exists():
        for c in csv.DictReader(CONTACTS.open(newline="", encoding="utf-8")):
            contacts[c["name"]] = c
    previous = {}
    if REGISTRY.exists():
        for r in csv.DictReader(REGISTRY.open(newline="", encoding="utf-8")):
            previous[r.get("Name", "")] = r

    seen, rows = {}, []
    for s in sources:
        name = (s.get("Name") or "").strip() or norm_domain(s.get("website", ""))
        c = contacts.get(name, {})
        website = c.get("website") or s.get("website", "")
        # Dedupe by NAME, not domain: distinct venues legitimately share a domain
        # (KCLS Bellevue vs Redmond, two Seattle Parks centers, Hilton-family hotels).
        key = slug_name(name) or norm_domain(website)
        if key in seen:
            continue
        seen[key] = True
        row = {k: "" for k in SHEET_HEADERS}
        row.update({
            "Name": name,
            "category": s.get("category", ""),
            "city": s.get("city", ""),
            "website": website,
            "phone": c.get("phone", ""),
            "phone_raw": c.get("phone_raw", ""),
            "phone_alt": c.get("phone_alt", ""),
            "phone_label": c.get("phone_label", ""),
            "department": c.get("department", ""),
            "contact_name": c.get("contact_name", ""),
            "contact_title": c.get("contact_title", ""),
            "Email": c.get("email", ""),
            "email_alt": c.get("email_alt", ""),
            "email_status": c.get("email_status", "unresolved"),
            "phone_status": c.get("phone_status", ""),
            "priority": s.get("priority", "3"),
            "call_status": "new" if c.get("phone") else "",
            "tracked_link": TRACK + slug(name),
            "source_url": c.get("source_url", ""),
            "notes": s.get("notes", ""),
        })
        # never lose what Mike already recorded
        prev = previous.get(name, {})
        for col in HUMAN_COLS:
            if prev.get(col):
                row[col] = prev[col]
        rows.append(row)

    rows.sort(key=_call_order)   # worked top-down: priority, then category

    with REGISTRY.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=SHEET_HEADERS)
        w.writeheader()
        w.writerows(rows)
    phones = sum(1 for r in rows if r["phone"])
    emails = sum(1 for r in rows if r["Email"])
    print(f"normalize: {len(rows)} venues, {phones} phones, {emails} emails -> {REGISTRY}")


def push_sources_to_mongo(rows):
    """Persist scraper-owned discovery fields after resolve-urls."""
    from sgc.repo import organizations

    updated = 0
    for row in rows:
        name = (row.get("Name") or "").strip()
        if not name:
            continue
        city = (row.get("city") or "").strip()
        key = org_dedupe_key("venue", name, None, city)
        from sgc.db import get_db

        existing = get_db()["organizations"].find_one({"kind": "venue", "dedupe_key": key})
        discovery = {
            "status": row.get("status", ""),
            "found": row.get("found", ""),
            "last_run": row.get("last_run", ""),
            "source_url": row.get("source_url", ""),
            "url_status": row.get("url_status", ""),
            "url_source": row.get("url_source", ""),
            "url_candidates": row.get("url_candidates", ""),
        }
        discovery = {k: v for k, v in discovery.items() if v}
        if existing:
            updates = {"updated_at": utcnow(), "attributes.discovery": discovery}
            website = (row.get("website") or "").strip()
            if website and not existing.get("website"):
                updates["website"] = website
                domain = normalize_domain(website)
                if domain and not existing.get("domain_normalized"):
                    updates["domain_normalized"] = domain
            get_db()["organizations"].update_one({"_id": existing["_id"]}, {"$set": updates})
        else:
            organizations.upsert_org(
                "venue",
                name,
                city=city,
                phones=([{"raw": row["phone"]}] if row.get("phone") else []),
                emails=([row["email"]] if row.get("email") else []),
                attributes={"discovery": discovery, "venue": {"category": row.get("category", "")}},
            )
        updated += 1
    if updated:
        print(f"resolve-urls: updated discovery on {updated} venue(s)")


def _incoming_phones(row):
    status, source = _phone_status(row.get("phone_status", ""))
    phones = []
    primary = _phone(row.get("phone", ""), status=status, source=source,
                     label=row.get("phone_label") or None)
    if primary:
        phones.append(primary)
    return phones


def _incoming_emails(row):
    emails = []
    primary = _email(row.get("Email", ""), status=row.get("email_status") or "unverified",
                     source="venue-sheet")
    if primary:
        emails.append(primary)
    return emails


def step_push(apply=False):
    """Upsert venues from venues.csv; scraper-owned fields only, never deletes."""
    from sgc.repo import organizations, runs
    from sgc.repo._util import merge_emails, merge_phones, utcnow

    if not REGISTRY.exists():
        raise SystemExit("run `normalize` first (no " + str(REGISTRY) + ")")
    rows = list(csv.DictReader(REGISTRY.open(newline="", encoding="utf-8")))
    existing_orgs = {org.get("name", ""): org for org in _venue_orgs()}
    csv_names = {(row.get("Name") or "").strip() for row in rows}
    missing = sorted(name for name in existing_orgs if name not in csv_names)
    print(f"push: {len(rows)} CSV row(s); {len(existing_orgs)} existing venue(s)")
    if missing:
        print(f"push: {len(missing)} venue(s) absent from CSV left untouched (missing_from_csv)")
    if not apply:
        for row in rows[:5]:
            print(f"  would upsert {row.get('Name', '')} ({row.get('city', '')})")
        print("push: dry-run, nothing written (use --apply)")
        return

    run_id = runs.start_run("venue_push", {"rows": len(rows), "missing_from_csv": len(missing)})
    written = 0
    errors = 0
    try:
        from sgc.db import get_db

        for row in rows:
            name = (row.get("Name") or "").strip()
            if not name:
                continue
            city = (row.get("city") or "").strip()
            key = org_dedupe_key("venue", name, None, city)
            existing = get_db()["organizations"].find_one({"kind": "venue", "dedupe_key": key})
            phones = _incoming_phones(row)
            emails = _incoming_emails(row)
            discovery = {
                "status": row.get("status", ""),
                "found": row.get("found", ""),
                "last_run": row.get("last_run", ""),
                "source_url": row.get("source_url", ""),
                "url_status": row.get("url_status", ""),
                "url_source": row.get("url_source", ""),
                "url_candidates": row.get("url_candidates", ""),
            }
            discovery = {k: v for k, v in discovery.items() if v}
            venue_attrs = {
                "category": row.get("category", ""),
                "priority": to_int(row.get("priority")),
                "tracked_link": row.get("tracked_link", ""),
                "source_url": row.get("source_url", ""),
                "department": row.get("department", ""),
                "contact_name": row.get("contact_name", ""),
                "contact_title": row.get("contact_title", ""),
                "phone_alt": row.get("phone_alt", ""),
                "email_alt": row.get("email_alt", ""),
            }
            venue_attrs = {k: v for k, v in venue_attrs.items() if v not in ("", None)}
            try:
                if existing:
                    updates = {
                        "updated_at": utcnow(),
                        "phones": merge_phones(existing.get("phones", []), phones),
                        "emails": merge_emails(existing.get("emails", []), emails),
                        "attributes.discovery": {**(existing.get("attributes") or {}).get("discovery", {}), **discovery},
                    }
                    for field, value in venue_attrs.items():
                        if value not in ("", None):
                            updates[f"attributes.venue.{field}"] = value
                    website = (row.get("website") or "").strip()
                    if website:
                        updates["website"] = website
                        domain = normalize_domain(website)
                        if domain and not existing.get("domain_normalized"):
                            updates["domain_normalized"] = domain
                    if city and not (existing.get("address") or {}).get("city"):
                        updates["address"] = {**(existing.get("address") or {}), "city": city}
                    get_db()["organizations"].update_one({"_id": existing["_id"]}, {"$set": updates})
                else:
                    organizations.upsert_org(
                        "venue",
                        name,
                        city=city,
                        emails=emails,
                        phones=phones,
                        attributes={"discovery": discovery, "venue": venue_attrs},
                    )
                written += 1
            except Exception as exc:  # noqa: BLE001
                errors += 1
                print(f"push failed for {name}: {exc}", file=sys.stderr)
        runs.finish_run(run_id, "ok" if not errors else "partial",
                        {"read": len(rows), "written": written, "errors": errors})
    except Exception as exc:
        runs.finish_run(run_id, "failed", {"written": written}, f"{type(exc).__name__}: {exc}")
        raise
    print(f"push: upserted {written} venue(s) ({errors} error(s)); no venue was deleted")


# Category order for the call list: who's most likely to say yes, first.
CATEGORY_RANK = {
    "nonprofit": 1, "college": 2, "library": 3, "public": 4, "coworking": 5,
    "makerspace": 6, "corporate": 7, "event_space": 8, "conference": 9,
    "hall": 10, "hotel": 11,
}
ANGLES = {
    "nonprofit": "Mission partnership — we bring our own food and insurance; your space helps local nonprofits.",
    "college": "Free community event + a student-volunteer pipeline; we provide a COI.",
    "library": "Community-room booking; free local tech event, no cost to you.",
    "public": "Community-center room; free local tech event for ~100 people.",
    "coworking": "Weekend event space at a nonprofit rate; we can offer Venue Sponsor recognition.",
    "makerspace": "Built for builders — power and WiFi are already the right shape for this.",
    "corporate": "In-kind sponsorship + employee engagement + sponsor visibility.",
    "event_space": "Weekend rental; nonprofit rate or Venue Sponsor recognition.",
    "conference": "Nonprofit rate for a 3-day community event (~100 people).",
    "hall": "Fellowship/community hall with tables and a kitchenette nearby.",
    "hotel": "Meeting space at a nonprofit rate; also solves out-of-town lodging.",
}


def category_rank(cat):
    return CATEGORY_RANK.get((cat or "").strip().lower(), 99)


def _call_order(r):
    try:
        value = r.get("priority")
        pri = int(str(value).strip()) if value not in (None, "") else 9
    except (TypeError, ValueError):
        pri = 9
    return (pri, category_rank(r.get("category")), (r.get("Name") or ""))


def step_call_list():
    """Build the prioritized call sheet (CSV + markdown) from MongoDB."""
    all_rows = [_registry_row(org) for org in _venue_orgs()]
    rows = [row for row in all_rows if (row.get("phone") or "").strip()]
    rows.sort(key=_call_order)

    headers = ["priority", "Name", "category", "city", "phone", "phone_raw",
               "phone_label", "department", "contact_name", "Email",
               "call_status", "best_angle", "notes"]
    with CALL_LIST_CSV.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        for row in rows:
            writer.writerow([
                row.get("priority", ""), row.get("Name", ""), row.get("category", ""),
                row.get("city", ""), row.get("phone_raw") or row.get("phone", ""),
                row.get("phone_raw", ""), row.get("phone_label", ""), row.get("department", ""),
                row.get("contact_name", ""), row.get("Email", ""), row.get("call_status", ""),
                ANGLES.get((row.get("category") or "").strip().lower(), ""), row.get("notes", ""),
            ])

    lines = ["# Venue Call List — Seattle GiveCamp 2026", "",
             "Generated from MongoDB (`organizations[kind=venue]`). Log calls with "
             "`python -m sgc.cli org call <domain> --outcome ...`.", ""]
    current = None
    for row in rows:
        priority = row.get("priority", "") or "?"
        if priority != current:
            current = priority
            lines += [f"## Priority {priority}", ""]
        bits = [f"- [ ] **{row.get('Name', '')}**"]
        phone = row.get("phone_raw") or row.get("phone", "")
        if phone:
            bits.append(f"`{phone}`")
        extra = " · ".join(
            value for value in [row.get("phone_label"), row.get("department"),
                                row.get("contact_name"), row.get("Email"), row.get("city")] if value
        )
        if extra:
            bits.append(extra)
        lines.append(" ".join(bits))
        angle = ANGLES.get((row.get("category") or "").strip().lower(), "")
        if angle:
            lines.append(f"  - Angle: {angle}")
        if (row.get("notes") or "").strip():
            lines.append(f"  - Note: {row['notes'].strip()}")
        lines.append("")
    CALL_LIST_MD.write_text("\n".join(lines), encoding="utf-8")

    by_priority = {}
    for row in rows:
        key = row.get("priority", "?")
        by_priority[key] = by_priority.get(key, 0) + 1
    summary = ", ".join(f"p{k}={v}" for k, v in sorted(by_priority.items()))
    print(f"call-list: {len(rows)} venues with a phone ({summary}); "
          f"{len(all_rows) - len(rows)} without a phone")
    print(f"  -> {CALL_LIST_CSV}")
    print(f"  -> {CALL_LIST_MD}")


def main():
    ap = argparse.ArgumentParser(description="Venue contact discovery (PRD #22)")
    ap.add_argument("step", choices=["export", "pull", "resolve-urls", "scrape", "normalize",
                                     "push", "call-list", "all"])
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--llm", action="store_true", help="enable local-LLM fallback")
    ap.add_argument("--delay", type=float, default=1.0, help="seconds between requests")
    ap.add_argument("--only", default=None, help="substring filter on venue name")
    ap.add_argument("--max-pages", type=int, default=DEFAULT_MAX_PAGES,
                    help="candidate pages to probe per site before the homepage")
    ap.add_argument("--ignore-robots", action="store_true",
                    help="ignore robots.txt (only for sites you have permission to check)")
    ap.add_argument("--rescan", action="store_true",
                    help="re-do rows that already have a status: rescan URLs flagged "
                         "'review', and re-scrape contacts (found/blocked/no_contacts)")
    ap.add_argument("--apply", action="store_true",
                    help="write push changes to MongoDB (default: dry-run)")
    ap.add_argument("--dry-run", action="store_true",
                    help="print the push plan and write nothing (default)")
    ap.add_argument("--local", action="store_true",
                    help="deprecated: no Google Sheets exist any more; CSV mode only")
    args = ap.parse_args()
    if args.local:
        print("--local is deprecated; venues are exported from MongoDB", file=sys.stderr)

    if args.step in ("export", "pull", "all"):
        step_pull() if args.step == "pull" else export_all()
    if args.step in ("resolve-urls", "all"):
        step_resolve_urls(args.limit, args.only, max(args.delay, 1.0), args.rescan)
    if args.step in ("scrape", "all"):
        step_scrape(args.limit, args.llm, args.delay, args.only,
                    args.max_pages, args.ignore_robots, args.rescan)
    if args.step in ("normalize", "all"):
        step_normalize()
    if args.step in ("call-list", "all"):
        step_call_list()
    if args.step in ("push", "all"):
        step_push(apply=args.apply and not args.dry_run)


if __name__ == "__main__":
    main()
