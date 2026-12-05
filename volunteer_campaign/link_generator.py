#!/usr/bin/env python3
"""Volunteer channel registry seeder (PRD 27).

Seeds ``channels`` from the PRD Appendix A list.  Idempotent: an existing
channel keeps its status, copy and tracked link.  The ``.md`` files under
``outreach/`` are imported once as ``copy.title`` / ``copy.body`` so posting
scripts never read a file.

Usage:
  python link_generator.py            # seed + import .md copy
  python link_generator.py --dry-run  # print the plan
  python link_generator.py --verify   # validate the registry
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from urllib.parse import urlencode

PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(PROJECT_ROOT / ".env", override=False)

from sgc.repo import campaigns, channels  # noqa: E402
from volunteer_campaign import _db  # noqa: E402

UTM_CAMPAIGN = "volunteer2026"
CAMPAIGN = _db.CAMPAIGN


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

    # LinkedIn
    dict(channel_id="linkedin-pnw-groups", channel_name="PNW dev groups + reshare", platform="linkedin",
         target_url="", notes="ask past volunteers to reshare",
         source="linkedin", medium="post", content="pnw_groups"),
]


def build_link(source: str, medium: str, content: str) -> str:
    params = {"utm_source": source, "utm_medium": medium, "utm_campaign": UTM_CAMPAIGN}
    if content:
        params["utm_content"] = content
    return f"{_db.signup_url()}?{urlencode(params)}"


def _seed_doc(spec: dict, priority: int) -> dict:
    return {
        "channel_id": spec["channel_id"],
        "campaign_slug": CAMPAIGN,
        "name": spec["channel_name"],
        "platform": spec["platform"],
        "target_url": spec.get("target_url", ""),
        "tracked_link": build_link(spec["source"], spec["medium"], spec.get("content", "")),
        "utm": {
            "source": spec["source"],
            "medium": spec["medium"],
            "content": spec.get("content", ""),
        },
        "status": "new",
        "priority": priority,
        "notes": ([{"text": spec["notes"], "at": None, "by": "seed"}] if spec.get("notes") else []),
    }


def _verify() -> bool:
    items = _db.channel_list()
    print(f"channels: {len(items)}")
    print(f"priorities: {[item.get('priority') for item in items]}")
    problems = []
    if len(items) != 26:
        problems.append(f"expected 26 channels, found {len(items)}")
    if sorted(item.get("priority", 0) for item in items) != list(range(1, 27)):
        problems.append("priority is not 1..26")
    for item in items:
        link = item.get("tracked_link", "")
        if not link.startswith(_db.signup_url()):
            problems.append(f"bad tracked link for {item.get('channel_id')}: {link!r}")
    if problems:
        for problem in problems:
            print(f"problem: {problem}", file=sys.stderr)
        return False
    print("channel registry: ok")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed the volunteer channel registry")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--export-md", action="store_true", help="also write outreach/*.md exports")
    args = parser.parse_args()

    if args.dry_run:
        for priority, spec in enumerate(CHANNELS, start=1):
            print(f"{priority:2d} {spec['channel_id']:<28} {spec['platform']:<14} "
                  f"{build_link(spec['source'], spec['medium'], spec.get('content', ''))}")
        print(f"[DRY RUN] {len(CHANNELS)} channel(s); nothing written.")
        return 0

    if args.verify:
        return 0 if _verify() else 1

    if not campaigns.get_campaign(CAMPAIGN):
        campaigns.upsert_campaign(
            {
                "slug": CAMPAIGN,
                "name": "Volunteer channel campaign 2026",
                "kind": "volunteer_recruitment",
                "year": 2026,
                "status": "active",
                "signup_url": _db.signup_url(),
                "utm_campaign": UTM_CAMPAIGN,
            }
        )

    created = 0
    for priority, spec in enumerate(CHANNELS, start=1):
        if channels.upsert_seed(_seed_doc(spec, priority)):
            created += 1
    print(f"seeded {created} new channel(s); {len(CHANNELS) - created} already existed")
    imported = _db.seed_copy_from_md()
    if imported:
        print(f"imported copy.title/body from {imported} .md file(s)")
    if args.export_md:
        for item in _db.channel_list():
            _db.export_md(item)
        print("exported outreach/*.md files")
    return 0 if _verify() else 1


if __name__ == "__main__":
    raise SystemExit(main())
