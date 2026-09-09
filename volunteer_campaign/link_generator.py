#!/usr/bin/env python3
"""
Seattle GiveCamp — Volunteer Channel Campaign: Link Generator (Phase 1)

Responsibilities:
  1. Ensure the "Volunteer Channels" tab exists in the Google Sheet.
  2. Seed the channel registry from the PRD Appendix A (idempotent — re-runs
     never duplicate rows and never overwrite an existing tracked link).
  3. Generate a unique UTM-tagged signup link per channel and write it back.

Modes:
  (default)      seed registry + generate tracked links (writes to the sheet)
  --dry-run      print the plan and sample links, write nothing
  --verify       read the tab back and validate headers/links, print a report

Usage:
  python link_generator.py
  python link_generator.py --dry-run
  python link_generator.py --verify
"""

import argparse
import os
import sys
from pathlib import Path
from urllib.parse import urlencode

import gspread
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env")

SHEET_URL = os.getenv("GOOGLE_SHEET_URL", "").strip()
SERVICE_ACCOUNT_FILE = os.getenv("SERVICE_ACCOUNT_FILE", "").strip()
TAB_NAME = os.getenv("VOLUNTEER_CHANNELS_TAB", "Volunteer Channels").strip()
SIGNUP_URL = os.getenv("VOLUNTEER_SIGNUP_URL", "https://givebutter.com/WlAKAi").strip()
UTM_CAMPAIGN = "volunteer2026"

HEADERS = [
    "channel_id",
    "channel_name",
    "platform",
    "target_url",
    "tracked_link",
    "copy",
    "status",
    "posted_at",
    "notes",
    "clicks_signups",
]

# ── Channel seed (from PRD Appendix A) ──────────────────────────────────────
# source = utm_source, medium = utm_medium, content = utm_content (may be "")
CHANNELS = [
    # Reddit
    dict(channel_id="reddit-r-seattle", channel_name="r/Seattle", platform="reddit",
         target_url="https://www.reddit.com/r/Seattle/", notes="check self-promo rules",
         source="reddit", medium="post", content="r_seattle"),
    dict(channel_id="reddit-r-seattlewa", channel_name="r/SeattleWA", platform="reddit",
         target_url="https://www.reddit.com/r/SeattleWA/", notes="check self-promo rules",
         source="reddit", medium="post", content="r_seattlewa"),
    dict(channel_id="reddit-r-programming", channel_name="r/programming", platform="reddit",
         target_url="https://www.reddit.com/r/programming/", notes="likely weekly thread only",
         source="reddit", medium="post", content="r_programming"),
    dict(channel_id="reddit-r-webdev", channel_name="r/webdev", platform="reddit",
         target_url="https://www.reddit.com/r/webdev/", notes="likely weekly thread only",
         source="reddit", medium="post", content="r_webdev"),
    dict(channel_id="reddit-r-csmajors", channel_name="r/csMajors", platform="reddit",
         target_url="https://www.reddit.com/r/csMajors/", notes="student angle",
         source="reddit", medium="post", content="r_csmajors"),
    dict(channel_id="reddit-r-cscareerquestions", channel_name="r/cscareerquestions", platform="reddit",
         target_url="https://www.reddit.com/r/cscareerquestions/", notes="resume/experience angle",
         source="reddit", medium="post", content="r_cscareerquestions"),
    dict(channel_id="reddit-r-hackathons", channel_name="r/hackathons", platform="reddit",
         target_url="https://www.reddit.com/r/hackathons/", notes="high-fit audience",
         source="reddit", medium="post", content="r_hackathons"),

    # Discord
    dict(channel_id="discord-uw-cse", channel_name="UW CSE Discord", platform="discord",
         target_url="", notes="#volunteer/#jobs channel; bot needs admin invite",
         source="discord", medium="post", content="uw_cse"),
    dict(channel_id="discord-uw-acm", channel_name="UW ACM Discord", platform="discord",
         target_url="", notes="bot needs admin invite",
         source="discord", medium="post", content="uw_acm"),
    dict(channel_id="discord-uwb-acm", channel_name="UW Bothell ACM Discord", platform="discord",
         target_url="", notes="bot needs admin invite",
         source="discord", medium="post", content="uwb_acm"),
    dict(channel_id="discord-seattle-tech", channel_name="Seattle tech Discords", platform="discord",
         target_url="", notes="look for #volunteer/#jobs channel",
         source="discord", medium="post", content="seattle_tech"),

    # Meetup
    dict(channel_id="meetup-newtech", channel_name="New Tech Seattle", platform="meetup",
         target_url="", notes="DM organizer directly",
         source="meetup", medium="dm", content="new_tech_seattle"),
    dict(channel_id="meetup-seattlejs", channel_name="Seattle JS", platform="meetup",
         target_url="", notes="DM organizer",
         source="meetup", medium="dm", content="seattle_js"),
    dict(channel_id="meetup-seattlepython", channel_name="Seattle Python", platform="meetup",
         target_url="", notes="DM organizer",
         source="meetup", medium="dm", content="seattle_python"),
    dict(channel_id="meetup-gdgseattle", channel_name="GDG Seattle", platform="meetup",
         target_url="", notes="DM organizer",
         source="meetup", medium="dm", content="gdg_seattle"),
    dict(channel_id="meetup-seattledevops", channel_name="Seattle DevOps", platform="meetup",
         target_url="", notes="DM organizer",
         source="meetup", medium="dm", content="seattle_devops"),
    dict(channel_id="meetup-aws-azure-ug", channel_name="AWS/Azure user groups", platform="meetup",
         target_url="", notes="DM organizer",
         source="meetup", medium="dm", content="aws_azure_ug"),

    # Listing sites
    dict(channel_id="idealist", channel_name="Idealist.org", platform="idealist",
         target_url="", notes="confirm 2026 listing is live",
         source="idealist", medium="listing", content=""),
    dict(channel_id="volunteermatch", channel_name="VolunteerMatch.org", platform="volunteermatch",
         target_url="", notes="listing already exists",
         source="volunteermatch", medium="listing", content=""),
    dict(channel_id="benevity", channel_name="Benevity", platform="benevity",
         target_url="", notes="request featured/promoted",
         source="benevity", medium="listing", content=""),
    dict(channel_id="geekwire", channel_name="GeekWire event calendar", platform="geekwire",
         target_url="", notes="free submission",
         source="geekwire", medium="listing", content=""),

    # Hackathon directories
    dict(channel_id="hackathon-unstop", channel_name="Unstop hackathon directory", platform="unstop",
         target_url="", notes="create our own listing",
         source="unstop", medium="listing", content=""),
    dict(channel_id="hackathon-devpost", channel_name="Devpost hackathon directory", platform="devpost",
         target_url="", notes="create our own listing",
         source="devpost", medium="listing", content=""),
    dict(channel_id="hackathon-mlh", channel_name="MLH (Major League Hacking)", platform="mlh",
         target_url="", notes="EVALUATE only — membership/partner inquiry",
         source="mlh", medium="listing", content=""),
    dict(channel_id="hackathon-hackerearth", channel_name="HackerEarth", platform="hackerearth",
         target_url="", notes="EVALUATE only — organizer signup",
         source="hackerearth", medium="listing", content=""),

    # LinkedIn / university / referral / sponsor
    dict(channel_id="linkedin-pnw-groups", channel_name="PNW dev groups + reshare", platform="linkedin",
         target_url="", notes="ask past volunteers to reshare",
         source="linkedin", medium="post", content="pnw_groups"),
    dict(channel_id="university-career-centers", channel_name="CS department career centers", platform="university",
         target_url="", notes="email coordinators",
         source="university", medium="email", content="career_centers"),
    dict(channel_id="referral-ambassadors", channel_name="Ambassador/team-captain", platform="referral",
         target_url="", notes="ask 5-10 alumni to recruit 2-3 each",
         source="referral", medium="referral", content="ambassadors"),
    dict(channel_id="sponsor-cross-promo", channel_name="Sponsor internal share", platform="sponsor",
         target_url="", notes="once sponsors locked",
         source="sponsor", medium="partner", content=""),
]


def build_link(source: str, medium: str, content: str) -> str:
    """Build a UTM-tagged signup link. utm_content is omitted when empty."""
    params = {"utm_source": source, "utm_medium": medium, "utm_campaign": UTM_CAMPAIGN}
    if content:
        params["utm_content"] = content
    return f"{SIGNUP_URL}?{urlencode(params)}"


def _validate_config() -> None:
    if not SHEET_URL:
        sys.exit("GOOGLE_SHEET_URL is empty — add it to volunteer_campaign/.env")
    if not SERVICE_ACCOUNT_FILE:
        sys.exit("SERVICE_ACCOUNT_FILE is empty — add it to volunteer_campaign/.env")


def _resolve_service_account_file() -> str:
    """SERVICE_ACCOUNT_FILE is stored relative to the volunteer_campaign dir."""
    p = Path(SERVICE_ACCOUNT_FILE)
    if p.is_absolute() and p.exists():
        return str(p)
    resolved = (PROJECT_ROOT / SERVICE_ACCOUNT_FILE).resolve()
    if not resolved.exists():
        sys.exit(f"Service account file not found: {resolved}")
    return str(resolved)


def _get_or_create_worksheet(spreadsheet: gspread.Spreadsheet) -> gspread.Worksheet:
    try:
        ws = spreadsheet.worksheet(TAB_NAME)
    except gspread.exceptions.WorksheetNotFound:
        ws = spreadsheet.add_worksheet(title=TAB_NAME, rows=1, cols=len(HEADERS))
        ws.update(values=[HEADERS], range_name="A1")
        print(f"Created worksheet '{TAB_NAME}' with headers.")
        return ws

    values = ws.get_all_values()
    if not values or not values[0] or values[0][: len(HEADERS)] != HEADERS:
        # Empty sheet (header row not yet written) or mismatched headers.
        ws.update(values=[HEADERS], range_name="A1")
        print(f"Wrote headers to existing worksheet '{TAB_NAME}'.")
    return ws


def _print_plan() -> None:
    print(f"Signup base URL: {SIGNUP_URL}")
    print(f"Channels: {len(CHANNELS)}\n")
    for c in CHANNELS:
        link = build_link(c["source"], c["medium"], c["content"])
        print(f"{c['channel_id']:<28} {c['platform']:<14} {link}")


def _seed_and_link(ws: gspread.Worksheet) -> None:
    values = ws.get_all_values()
    existing_ids = {row[0] for row in values[1:] if row and row[0]}

    new_rows = []
    link_updates = []  # (row_number, tracked_link)

    for c in CHANNELS:
        link = build_link(c["source"], c["medium"], c["content"])
        row = [
            c["channel_id"], c["channel_name"], c["platform"], c["target_url"],
            link, "", "linked", "", c["notes"], "",
        ]
        if c["channel_id"] in existing_ids:
            # Idempotent: fill the link only if the existing row has none.
            idx = next(i for i, r in enumerate(values) if r and r[0] == c["channel_id"])
            existing_link = values[idx][4] if len(values[idx]) > 4 else ""
            if not existing_link.strip():
                link_updates.append((idx + 1, link))
        else:
            new_rows.append(row)

    if new_rows:
        ws.append_rows(new_rows)
        print(f"Appended {len(new_rows)} new channel rows.")
    else:
        print("No new channels to append.")

    for row_num, link in link_updates:
        ws.update_cell(row_num, 5, link)
        print(f"Filled tracked_link for row {row_num}.")


def _verify(ws: gspread.Worksheet) -> bool:
    values = ws.get_all_values()
    print(f"\nVerification of '{TAB_NAME}':")
    print(f"  Rows (incl. header): {len(values)}")
    if not values:
        print("  ✗ empty sheet")
        return False

    header_ok = values[0][: len(HEADERS)] == HEADERS
    print(f"  Headers correct: {'✓' if header_ok else '✗'}")

    data = values[1:]
    problems = []
    seen = set()
    for r in data:
        if not r or not r[0]:
            continue
        cid = r[0]
        if cid in seen:
            problems.append(f"duplicate channel_id: {cid}")
        seen.add(cid)
        link = r[4] if len(r) > 4 else ""
        if not link.startswith(SIGNUP_URL):
            problems.append(f"bad link for {cid}: {link!r}")
        elif "utm_source=" not in link or "utm_campaign=" not in link:
            problems.append(f"missing UTM params for {cid}: {link!r}")

    print(f"  Unique channels: {len(seen)}")
    print(f"  Channels with tracked link: {sum(1 for r in data if r and len(r) > 4 and r[4].startswith(SIGNUP_URL))}")
    if problems:
        print("  ✗ problems:")
        for p in problems:
            print(f"      - {p}")
        return False
    print("  ✓ all checks passed")
    print("\nSample links:")
    for r in data[:5]:
        if r and len(r) > 4:
            print(f"    {r[0]:<28} {r[4]}")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Volunteer Channel link generator")
    parser.add_argument("--dry-run", action="store_true", help="print plan, write nothing")
    parser.add_argument("--verify", action="store_true", help="read back and validate")
    args = parser.parse_args()

    _validate_config()

    # Truly read-only: no network, no sheet writes.
    if args.dry_run:
        _print_plan()
        return

    sa_file = _resolve_service_account_file()

    print(f"Connecting to sheet via service account ...")
    gc = gspread.service_account(filename=sa_file)
    try:
        spreadsheet = gc.open_by_url(SHEET_URL)
    except Exception as e:
        sys.exit(f"Could not open sheet. Confirm '{sa_file}' (client_email) has Editor access.\nError: {e}")

    ws = _get_or_create_worksheet(spreadsheet)

    if args.verify:
        ok = _verify(ws)
        sys.exit(0 if ok else 1)

    _seed_and_link(ws)
    print("Done.")

    # Always verify after a real write.
    ok = _verify(ws)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
