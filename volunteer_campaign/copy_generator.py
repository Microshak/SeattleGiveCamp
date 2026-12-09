#!/usr/bin/env python3
"""
Seattle GiveCamp — Volunteer Channel Campaign: Copy Generator (Phase 2)

Drafts per-channel outreach copy using the local LLM, then writes the draft
back to the "Volunteer Channels" sheet (copy column) and to files under
`outreach/`. Nothing is posted automatically.

Modes:
  (default)        draft copy for every channel whose copy column is empty
  --dry-run        show the plan + which prompts would run; no LLM, no writes
  --channel <id>   draft copy for a single channel_id
  --limit N        draft copy for at most N channels (useful for a smoke test)
  --verify         report how many channels currently have copy

Usage:
  python copy_generator.py --limit 1          # smoke test one channel
  python copy_generator.py --channel meetup-newtech
  python copy_generator.py                    # full run
"""

import argparse
import os
import sys
from pathlib import Path

import yaml
from dotenv import load_dotenv
from openai import OpenAI

PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
load_dotenv(PROJECT_ROOT / ".env")

LLM_BASE_URL = os.getenv("LLM_BASE_URL", "http://localhost:8080/v1").strip()
LLM_MODEL = os.getenv("LLM_MODEL", "").strip()
SIGNUP_URL = os.getenv("VOLUNTEER_SIGNUP_URL", "https://givebutter.com/WlAKAi").strip()

FACTS_YAML = REPO_ROOT / "facts.yaml"
OUTREACH_DIR = PROJECT_ROOT / "outreach"

SYSTEM_PROMPT = (
    "You are drafting outreach copy for Seattle GiveCamp, a volunteer-led "
    "501(c)(3) nonprofit that runs a weekend hackathon where tech volunteers "
    "build software for local nonprofits.\n\n"
    "Rules:\n"
    "- Use ONLY the facts provided in the profile below. Do NOT invent dates, "
    "numbers, statistics, sponsors, or claims.\n"
    "- Write ONLY the copy itself. No preamble, no 'Subject:', no markdown "
    "code fences, no commentary.\n"
    "- Include the provided signup link exactly once, verbatim.\n"
    "- Never use placeholders like [Your Name], [Date], [Link], or [URL]. "
    "Sign with the real contact name from the profile.\n"
    "- Keep it within the requested length.\n"
    "- Match the requested tone and platform."
)

# Per-platform instruction suffix added to the user prompt.
PLATFORM_INSTRUCTIONS = {
    "reddit": (
        "Platform: Reddit ({channel_name}).\n"
        "Write a community-first post/comment. No marketing-speak, no hashtags, "
        "no emoji, no ALL-CAPS. Acknowledge it is volunteer/pro-bono. One clear "
        "call-to-action (the signup link). Note for the operator: check this "
        "subreddit's self-promotion rules (many require posting in a weekly "
        "thread). Max 200 words."
    ),
    "discord": (
        "Platform: Discord ({channel_name}).\n"
        "Write a short, casual announcement for a #volunteer/#jobs channel. "
        "Respect channel rules. One clear link. Max 120 words."
    ),
    "meetup": (
        "Platform: Meetup — this is a direct message TO THE ORGANIZER of "
        "{channel_name}.\n"
        "Write a warm, professional, chat-style message asking the organizer to "
        "share our volunteer signup link with their members. ONE clear ask: share "
        "the link. Do not ask for a table or speaking slot. Greet with exactly "
        "\"Hi [Organizer's Name],\". End with the closing sentence — do NOT add a "
        "sign-off or signature block (no 'Best regards', no name/email/phone). "
        "Max 150 words."
    ),
    "linkedin": (
        "Platform: LinkedIn ({channel_name}).\n"
        "Write a short professional post designed for past volunteers to "
        "reshare. Max 150 words."
    ),
    "volunteermatch": (
        "Platform: VolunteerMatch listing ({channel_name}).\n"
        "Write a concise volunteer-opportunity description. Max 200 words."
    ),
    "idealist": (
        "Platform: Idealist listing ({channel_name}).\n"
        "Write a concise volunteer-opportunity description. Max 200 words."
    ),
    "benevity": (
        "Platform: Benevity corporate-volunteering listing ({channel_name}).\n"
        "Write a concise opportunity description aimed at corporate employees "
        "logging volunteer hours. Max 200 words."
    ),
    "geekwire": (
        "Platform: GeekWire event-calendar listing ({channel_name}).\n"
        "Write a concise event listing. Max 200 words."
    ),
    "university": (
        "Platform: email to a university CS career-center coordinator "
        "({channel_name}).\n"
        "Write a short, student-friendly email highlighting the resume/portfolio/"
        "real-world-experience angle. Max 180 words."
    ),
    "referral": (
        "Platform: message to past volunteers ({channel_name}).\n"
        "Write a short message asking each past volunteer to personally recruit "
        "2-3 people they know. Peer referral angle. Max 120 words."
    ),
    "sponsor": (
        "Platform: internal-share message a sponsor or ERG leader can post to "
        "their employees ({channel_name}).\n"
        "Write a short message they can paste into a Slack/Teams channel. "
        "Max 150 words."
    ),
}
DEFAULT_INSTRUCTION = (
    "Write a short, clear outreach message for {channel_name}. Max 150 words."
)


def _load_profile_text() -> str:
    """Build a compact facts block from facts.yaml (no secrets).

    facts.yaml replaced the archived FormFillerouter/givecamp_profile.yaml; it is
    the single source for event facts, so this prompt cannot carry a stale venue.
    """
    if not FACTS_YAML.exists():
        return "Seattle GiveCamp is a 501(c)(3) nonprofit that runs a weekend hackathon for local nonprofits."
    data = yaml.safe_load(FACTS_YAML.read_text(encoding="utf-8")) or {}
    org = data.get("org") or {}
    contact = data.get("contact") or {}
    event = data.get("event") or {}
    links = data.get("links") or {}
    dates = event.get("dates") or {}
    address = org.get("address") or {}
    venue = event.get("venue")
    start = dates.get("start")
    end = dates.get("end")
    when = f"{start} to {end}" if start and end else (start or "dates not announced")
    tiers = ", ".join(
        f"{tier.get('name', '')} ${tier.get('amount', '')}"
        for tier in data.get("tiers") or []
        if tier.get("name")
    )
    lines = [
        f"Organization: {org.get('legal_name', 'Seattle GiveCamp')} "
        f"({org.get('status', '501(c)(3) nonprofit')})",
        f"Website: {links.get('site', 'https://seattlegivecamp.org')}",
        f"EIN: {org.get('ein', '')}",
        f"Founded: {org.get('founded', '')}",
        f"Contact: {contact.get('email', '')}",
        f"Address: {address.get('line1', '')}, {address.get('city', '')}, "
        f"{address.get('state', '')} {address.get('zip', '')}",
        "",
        f"Event: {event.get('name', 'Seattle GiveCamp')} {event.get('year', '')}",
        f"Dates: {when}",
        f"Venue: {venue or 'announced soon'}",
        "",
        f"Donate: {links.get('donate', '')}",
        f"Sponsorship tiers: {tiers}",
    ]
    return "\n".join(lines).strip()


def _resolve_model(client: OpenAI) -> str:
    if LLM_MODEL:
        return LLM_MODEL
    try:
        models = client.models.list()
        if models.data:
            return models.data[0].id
    except Exception:
        pass
    return "phi-4"


def _draft(client: OpenAI, model: str, platform: str, channel_name: str,
           tracked_link: str, profile_text: str) -> str:
    instruction = PLATFORM_INSTRUCTIONS.get(
        platform, DEFAULT_INSTRUCTION
    ).format(channel_name=channel_name)

    user = (
        f"{profile_text}\n\n"
        f"Channel: {channel_name}\n"
        f"Signup link to include (verbatim, exactly once): {tracked_link}\n\n"
        f"{instruction}"
    )

    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user},
        ],
        temperature=0.4,
        max_tokens=1024,
    )
    msg = resp.choices[0].message
    content = (msg.content or "").strip()
    if content:
        return content
    reasoning = getattr(msg, "reasoning_content", None) or ""
    return reasoning.strip()


def _collect_targets(only_channel: str, limit: int, force: bool):
    from volunteer_campaign import _db

    targets = []
    for item in _db.channel_list():
        channel_id = item.get("channel_id", "")
        if only_channel and channel_id != only_channel:
            continue
        copy = (item.get("copy") or {}).get("text", "")
        status = item.get("status", "")
        if status in ("sent", "posted"):
            continue
        if copy.strip() and not force:
            continue
        if status in ("rejected", "skipped") and not force:
            continue
        targets.append(
            {
                "channel_id": channel_id,
                "channel_name": item.get("name", ""),
                "platform": item.get("platform", ""),
                "tracked_link": item.get("tracked_link", ""),
            }
        )
        if limit and len(targets) >= limit:
            break
    return targets


def main() -> None:
    parser = argparse.ArgumentParser(description="Volunteer Channel copy generator")
    parser.add_argument("--dry-run", action="store_true", help="show plan, no LLM, no writes")
    parser.add_argument("--channel", help="only process this channel_id")
    parser.add_argument("--limit", type=int, help="process at most N channels")
    parser.add_argument("--force", action="store_true", help="regenerate even if copy exists")
    parser.add_argument("--verify", action="store_true", help="report copy coverage")
    parser.add_argument("--export-md", action="store_true", help="also write outreach/*.md exports")
    args = parser.parse_args()

    from volunteer_campaign import _db

    profile_text = _load_profile_text()
    targets = _collect_targets(args.channel, args.limit, args.force)

    if args.verify:
        total = len(_db.channel_list())
        with_copy = sum(
            1 for item in _db.channel_list() if ((item.get("copy") or {}).get("text") or "").strip()
        )
        print(f"Copy coverage: {with_copy}/{total} channels have draft copy.")
        return

    print(f"Channels to draft: {len(targets)}")
    if not targets:
        print("Nothing to do — every channel already has copy (or is resolved).")
        return

    if args.dry_run:
        for target in targets:
            print(f"  - {target['channel_id']:<28} {target['platform']:<14} {target['tracked_link']}")
        print("\n[DRY RUN] no LLM calls, no writes.")
        return

    client = OpenAI(base_url=LLM_BASE_URL, api_key="not-needed", timeout=300.0)
    model = _resolve_model(client)
    print(f"Using model: {model} @ {LLM_BASE_URL}")

    done = 0
    for target in targets:
        print(f"\nDrafting: {target['channel_id']} ({target['channel_name']}) ...")
        try:
            copy = _draft(client, model, target["platform"], target["channel_name"],
                          target["tracked_link"], profile_text)
        except Exception as exc:
            print(f"  ✗ LLM error for {target['channel_id']}: {exc}")
            continue
        if not copy.strip():
            print(f"  ✗ empty response for {target['channel_id']}")
            continue
        _db.set_copy(target["channel_id"], copy, model=model, generated_at=_db.now(), format="text")
        current = _db.channel(target["channel_id"]) or {}
        if current.get("status") in ("new", "linked"):
            _db.set_status(target["channel_id"], "drafted")
        if args.export_md:
            _db.export_md(_db.channel(target["channel_id"]))
        print(f"  ✓ {len(copy)} chars → MongoDB")
        done += 1

    print(f"\nDone. Drafted {done}/{len(targets)} channels.")


if __name__ == "__main__":
    main()
