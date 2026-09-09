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

import gspread
import yaml
from dotenv import load_dotenv
from openai import OpenAI

PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent
load_dotenv(PROJECT_ROOT / ".env")

SHEET_URL = os.getenv("GOOGLE_SHEET_URL", "").strip()
SERVICE_ACCOUNT_FILE = os.getenv("SERVICE_ACCOUNT_FILE", "").strip()
TAB_NAME = os.getenv("VOLUNTEER_CHANNELS_TAB", "Volunteer Channels").strip()
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "http://localhost:8080/v1").strip()
LLM_MODEL = os.getenv("LLM_MODEL", "").strip()
SIGNUP_URL = os.getenv("VOLUNTEER_SIGNUP_URL", "https://givebutter.com/WlAKAi").strip()

PROFILE_YAML = REPO_ROOT / "FormFillerouter" / "givecamp_profile.yaml"
OUTREACH_DIR = PROJECT_ROOT / "outreach"

HEADERS = [
    "channel_id", "channel_name", "platform", "target_url",
    "tracked_link", "copy", "status", "posted_at", "notes", "clicks_signups",
]
COL = {name: i for i, name in enumerate(HEADERS)}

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
    """Build a compact facts block from givecamp_profile.yaml (no secrets)."""
    if not PROFILE_YAML.exists():
        return "Seattle GiveCamp is a 501(c)(3) nonprofit that runs a weekend hackathon for local nonprofits."
    data = yaml.safe_load(PROFILE_YAML.read_text())
    org = data.get("org", {})
    contact = data.get("contact", {})
    event = data.get("event", {})
    mission = data.get("mission", {})
    social = data.get("social", {})

    addr = contact.get("mailing_address", {})
    lines = [
        f"Organization: {org.get('legal_name', 'Seattle GiveCamp')} ({org.get('type', '501(c)(3) nonprofit')})",
        f"Website: {org.get('website', 'https://seattlegivecamp.org')}",
        f"EIN: {org.get('ein', '')}",
        f"Founded: {org.get('year_founded', '')}",
        f"Contact: {contact.get('name', '')}, {contact.get('title', '')} <{contact.get('email', '')}>",
        f"Phone: {contact.get('phone', '')}",
        f"Address: {addr.get('street', '')}, {addr.get('city', '')}, {addr.get('state', '')} {addr.get('zip', '')}",
        "",
        f"Event: {event.get('name', 'Seattle GiveCamp')}",
        f"Date: {event.get('date_2026', '')}",
        f"Location: {event.get('location', '')}",
        f"Years running: {event.get('years_running', '')}",
        f"Nonprofits served/year: {event.get('nonprofits_served_per_year', '')}",
        f"Volunteers/year: {event.get('volunteers_per_year', '')}",
        "",
        f"Mission: {mission.get('one_sentence', '')}",
        mission.get("paragraph", ""),
        "",
        f"Impact: {mission.get('impact_statement', '')}",
        "",
        f"LinkedIn: {social.get('linkedin', '')}",
        f"YouTube: {social.get('youtube', '')}",
    ]
    return "\n".join(lines).strip()


def _resolve_service_account_file() -> str:
    p = Path(SERVICE_ACCOUNT_FILE)
    if p.is_absolute() and p.exists():
        return str(p)
    resolved = (PROJECT_ROOT / SERVICE_ACCOUNT_FILE).resolve()
    if not resolved.exists():
        sys.exit(f"Service account file not found: {resolved}")
    return str(resolved)


def _get_worksheet() -> gspread.Worksheet:
    gc = gspread.service_account(filename=_resolve_service_account_file())
    sh = gc.open_by_url(SHEET_URL)
    try:
        return sh.worksheet(TAB_NAME)
    except gspread.exceptions.WorksheetNotFound:
        sys.exit(f"Worksheet '{TAB_NAME}' not found — run link_generator.py first.")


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


def _collect_targets(ws: gspread.Worksheet, only_channel: str, limit: int, force: bool):
    values = ws.get_all_values()
    targets = []
    for row in values[1:]:
        if not row or not row[0]:
            continue
        channel_id = row[0]
        if only_channel and channel_id != only_channel:
            continue
        copy = row[COL["copy"]] if len(row) > COL["copy"] else ""
        status = row[COL["status"]] if len(row) > COL["status"] else ""
        if copy.strip() and not force:
            continue  # already drafted
        if status in ("posted", "rejected", "skipped") and not force:
            continue  # don't draft copy for channels already resolved
        tracked_link = row[COL["tracked_link"]] if len(row) > COL["tracked_link"] else ""
        channel_name = row[COL["channel_name"]] if len(row) > COL["channel_name"] else ""
        platform = row[COL["platform"]] if len(row) > COL["platform"] else ""
        targets.append({
            "channel_id": channel_id,
            "channel_name": channel_name,
            "platform": platform,
            "tracked_link": tracked_link,
            "row_num": values.index(row),  # 0-based in values; +1 for sheet row
        })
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
    args = parser.parse_args()

    if not SHEET_URL or not SERVICE_ACCOUNT_FILE:
        sys.exit("Set GOOGLE_SHEET_URL and SERVICE_ACCOUNT_FILE in volunteer_campaign/.env")

    ws = _get_worksheet()
    profile_text = _load_profile_text()
    targets = _collect_targets(ws, args.channel, args.limit, args.force)

    if args.verify:
        values = ws.get_all_values()
        total = sum(1 for r in values[1:] if r and r[0])
        with_copy = sum(1 for r in values[1:] if r and len(r) > COL["copy"] and r[COL["copy"]].strip())
        print(f"Copy coverage: {with_copy}/{total} channels have draft copy.")
        return

    print(f"Channels to draft: {len(targets)}")
    if not targets:
        print("Nothing to do — every channel already has copy (or is resolved).")
        return

    if args.dry_run:
        for t in targets:
            print(f"  - {t['channel_id']:<28} {t['platform']:<14} {t['tracked_link']}")
        print("\n[DRY RUN] no LLM calls, no writes.")
        return

    client = OpenAI(base_url=LLM_BASE_URL, api_key="not-needed", timeout=300.0)
    model = _resolve_model(client)
    print(f"Using model: {model} @ {LLM_BASE_URL}")

    OUTREACH_DIR.mkdir(parents=True, exist_ok=True)
    done = 0
    for t in targets:
        print(f"\nDrafting: {t['channel_id']} ({t['channel_name']}) ...")
        try:
            copy = _draft(client, model, t["platform"], t["channel_name"],
                          t["tracked_link"], profile_text)
        except Exception as e:
            print(f"  ✗ LLM error for {t['channel_id']}: {e}")
            continue
        if not copy.strip():
            print(f"  ✗ empty response for {t['channel_id']}")
            continue

        # Write to sheet (copy column) + advance status if still 'linked'.
        row_num = t["row_num"] + 1  # sheet 1-based; t['row_num'] is values-index
        ws.update_cell(row_num, COL["copy"] + 1, copy)
        values = ws.get_all_values()
        cur_status = values[t["row_num"]][COL["status"]] if len(values[t["row_num"]]) > COL["status"] else ""
        if cur_status == "linked":
            ws.update_cell(row_num, COL["status"] + 1, "drafted")

        # Write file.
        out_file = OUTREACH_DIR / f"{t['channel_id']}.md"
        out_file.write_text(
            f"# {t['channel_name']}\n\n"
            f"Channel: `{t['channel_id']}` | Platform: `{t['platform']}`\n\n"
            f"Tracked link: {t['tracked_link']}\n\n---\n\n{copy}\n"
        )
        print(f"  ✓ {len(copy)} chars → sheet + {out_file.relative_to(PROJECT_ROOT)}")
        done += 1

    print(f"\nDone. Drafted {done}/{len(targets)} channels.")


if __name__ == "__main__":
    main()
