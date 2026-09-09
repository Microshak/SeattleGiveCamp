#!/usr/bin/env python3
"""
send_next.py — autonomous Meetup volunteer-recruitment sender.

Sends the next "drafted" Meetup channel DM using a persistent, already-logged-in
Chrome profile. Enforces a minimum interval between sends, detects a logged-out
session (stops instead of retry-looping), and optionally alerts via Telegram.

If a channel's recipient cannot be messaged (e.g. they don't accept direct
messages), the channel is marked "skipped" in the sheet and the script moves on
to the next drafted channel, instead of getting stuck retrying it.

This is a standalone script: it does NOT depend on DeepSeek Harness. Run it
directly, or put it on a schedule (cron / systemd timer).

Usage:
  python3 send_next.py                  # send next channel (if interval elapsed)
  python3 send_next.py --dry-run        # show what WOULD be sent; no browser, no send
  python3 send_next.py --force          # ignore the rate-limit interval
  python3 send_next.py --headless       # run Chrome headless
  python3 send_next.py --reset-state    # clear the last_send timestamp (for testing)

Cron example (every 12h at 9am/9pm):
  0 9,21 * * * cd /home/microshak/Source/SeattleGiveCamp/volunteer_campaign && \
    /usr/bin/python3 send_next.py \
    >> /home/microshak/Source/SeattleGiveCamp/logs/meetup_send.log 2>&1

Requirements: python3 with `playwright`, `gspread`, `python-dotenv`, and `requests`
(the system python3 on this machine has all four).

Exit codes:
  0 = sent, or nothing to do (queue empty / interval not elapsed)
  2 = logged out (needs manual re-seed) or another hard failure
"""

import argparse
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import gspread
import requests
from dotenv import load_dotenv

# ─────────────────────────────────────────────────────────────────────────────
# Config
# ─────────────────────────────────────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent
load_dotenv(PROJECT_ROOT / ".env")


def _env(key, default=""):
    return os.getenv(key, default).strip()


SHEET_URL = _env("GOOGLE_SHEET_URL")
SERVICE_ACCOUNT_FILE = _env("SERVICE_ACCOUNT_FILE")
TAB_NAME = _env("VOLUNTEER_CHANNELS_TAB", "Volunteer Channels")
MEETUP_PROFILE_DIR = _env("MEETUP_PROFILE_DIR", "./.profiles/meetup")
# Resolve profile dir relative to this script if it's a relative path.
_mp = Path(MEETUP_PROFILE_DIR)
if not _mp.is_absolute():
    _mp = (PROJECT_ROOT / _mp).resolve()
MEETUP_PROFILE_DIR = str(_mp)

CDP_PORT = int(_env("CDP_PORT", "9222"))
SEND_INTERVAL_HOURS = float(_env("AUTOPOST_RATE_LIMIT_HOURS", _env("SEND_INTERVAL_HOURS", "12")))
LOG_DIR = REPO_ROOT / "logs"
LOG_FILE = LOG_DIR / "meetup_send.log"
STATE_FILE = LOG_DIR / "meetup_send_state.json"
TELEGRAM_BOT_TOKEN = _env("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = _env("TELEGRAM_CHAT_ID")

HEADERS = [
    "channel_id", "channel_name", "platform", "target_url",
    "tracked_link", "copy", "status", "posted_at", "notes", "clicks_signups",
]
COL = {name: i for i, name in enumerate(HEADERS)}

MD_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")

LOG_DIR.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_FILE),
    ],
)
log = logging.getLogger("send_next")


# ─────────────────────────────────────────────────────────────────────────────
# Small helpers
# ─────────────────────────────────────────────────────────────────────────────
def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def plain_text(copy: str) -> str:
    """Convert markdown links [x](url) -> url; Meetup messages are plain text."""
    return MD_LINK.sub(r"\2", copy).strip()


def resolve_service_account_file() -> str:
    p = Path(SERVICE_ACCOUNT_FILE)
    if p.is_absolute() and p.exists():
        return str(p)
    resolved = (PROJECT_ROOT / SERVICE_ACCOUNT_FILE).resolve()
    if not resolved.exists():
        sys.exit(f"Service account file not found: {resolved}")
    return str(resolved)


def get_worksheet() -> gspread.Worksheet:
    gc = gspread.service_account(filename=resolve_service_account_file())
    sh = gc.open_by_url(SHEET_URL)
    try:
        return sh.worksheet(TAB_NAME)
    except gspread.exceptions.WorksheetNotFound:
        sys.exit(f"Worksheet '{TAB_NAME}' not found.")


def drafted_meetup_channels(ws: gspread.Worksheet):
    """Return every 'drafted' Meetup channel (sendable candidates), in sheet order."""
    channels = []
    for row in ws.get_all_values()[1:]:
        if not row or not row[0]:
            continue
        if row[COL["platform"]] != "meetup":
            continue
        if row[COL["status"]] != "drafted":
            continue
        copy = row[COL["copy"]] if len(row) > COL["copy"] else ""
        if not copy.strip():
            continue
        target_url = row[COL["target_url"]] if len(row) > COL["target_url"] else ""
        if not target_url.startswith("https://www.meetup.com/"):
            log.warning("channel %s has no meetup target_url; skipping", row[0])
            continue
        channels.append({
            "channel_id": row[0],
            "channel_name": row[COL["channel_name"]],
            "platform": row[COL["platform"]],
            "target_url": target_url,
            "copy": plain_text(copy),
        })
    return channels


def find_next_channel(ws: gspread.Worksheet):
    """Return the first 'drafted' Meetup channel, or None."""
    channels = drafted_meetup_channels(ws)
    return channels[0] if channels else None


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text())
        except Exception:
            return {}
    return {}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=2))


def interval_elapsed(state: dict) -> bool:
    last = state.get("last_send")
    if not last:
        return True
    try:
        last_dt = datetime.fromisoformat(last)
    except Exception:
        return True
    age_hours = (datetime.now(timezone.utc) - last_dt).total_seconds() / 3600
    return age_hours >= SEND_INTERVAL_HOURS


def telegram_notify(text: str) -> None:
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
            json={"chat_id": TELEGRAM_CHAT_ID, "text": text},
            timeout=10,
        )
    except Exception as e:
        log.warning("telegram notify failed: %s", e)


# ─────────────────────────────────────────────────────────────────────────────
# Chrome lifecycle
# ─────────────────────────────────────────────────────────────────────────────
def cdp_ready(port: int, timeout: float = 60.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            r = requests.get(f"http://127.0.0.1:{port}/json/version", timeout=2)
            if r.status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(1)
    return False


def chrome_exe() -> str:
    return shutil.which("google-chrome") or shutil.which("google-chrome-stable") or "/opt/google/chrome/chrome"


def launch_chrome(headless: bool):
    args = [
        chrome_exe(),
        f"--user-data-dir={MEETUP_PROFILE_DIR}",
        f"--remote-debugging-port={CDP_PORT}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-crash-reporter",
        "about:blank",
    ]
    if headless:
        args.append("--headless=new")
    return subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ─────────────────────────────────────────────────────────────────────────────
# Meetup actions
# ─────────────────────────────────────────────────────────────────────────────
def is_logged_in(page) -> bool:
    page.goto("https://www.meetup.com/home/", wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(4000)
    # Logged-in users land on /home/; logged-out users get bounced to login.
    return "/home" in page.url and "/login" not in page.url


def send_channel(ctx, channel: dict) -> bool:
    page = ctx.pages[0]
    existing_urls = {pg.url for pg in ctx.pages}

    page.goto(channel["target_url"], wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(5000)

    msg_btn = page.get_by_role("button", name="Message")
    if msg_btn.count() == 0:
        msg_btn = page.locator("button:has-text('Message')")
    if msg_btn.count() == 0:
        log.error("no 'Message' button found on %s", channel["target_url"])
        return False
    msg_btn.first.click()
    page.wait_for_timeout(4500)

    # The click opens a NEW tab; prefer the tab we didn't have before.
    msg_page = None
    for pg in ctx.pages:
        if "/messages/" in pg.url and pg.url not in existing_urls:
            msg_page = pg
            break
    if msg_page is None:
        msg_page = next((pg for pg in ctx.pages if "/messages/" in pg.url), None)
    if msg_page is None:
        log.error("message tab did not open for %s", channel["channel_id"])
        return False
    msg_page.bring_to_front()
    msg_page.wait_for_timeout(2000)

    ta = msg_page.locator("textarea:visible").first
    ta.fill(channel["copy"])
    msg_page.wait_for_timeout(1000)

    send_btn = msg_page.locator('button[aria-label="Send a message..."]:visible').first
    send_btn.click()
    msg_page.wait_for_timeout(4000)

    after = ta.input_value()
    if after.strip():
        log.error("send may have failed for %s — textarea not cleared", channel["channel_id"])
        return False
    return True


def mark_sent(ws: gspread.Worksheet, channel_id: str) -> None:
    values = ws.get_all_values()
    for i, r in enumerate(values):
        if r and r[0] == channel_id:
            ws.update_cell(i + 1, COL["status"] + 1, "sent")
            ws.update_cell(i + 1, COL["posted_at"] + 1, now_iso())
            break


def mark_skipped(ws: gspread.Worksheet, channel_id: str, reason: str) -> None:
    """Mark a channel not-sendable (e.g. recipient doesn't accept messages) and
    record the reason, so it is not re-picked as 'drafted' in future runs."""
    values = ws.get_all_values()
    for i, r in enumerate(values):
        if r and r[0] == channel_id:
            ws.update_cell(i + 1, COL["status"] + 1, "skipped")
            existing = r[COL["notes"]] if len(r) > COL["notes"] else ""
            new_notes = (existing + " | " if existing else "") + reason
            ws.update_cell(i + 1, COL["notes"] + 1, new_notes)
            break


# ─────────────────────────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────────────────────────
def main() -> int:
    ap = argparse.ArgumentParser(description="Send the next Meetup volunteer-recruitment DM")
    ap.add_argument("--dry-run", action="store_true", help="show plan, send nothing, no browser")
    ap.add_argument("--force", action="store_true", help="ignore the rate-limit interval")
    ap.add_argument("--headless", action="store_true", help="run Chrome headless")
    ap.add_argument("--reset-state", action="store_true", help="clear last_send timestamp and exit")
    args = ap.parse_args()

    if not SHEET_URL or not SERVICE_ACCOUNT_FILE:
        sys.exit("Set GOOGLE_SHEET_URL and SERVICE_ACCOUNT_FILE in volunteer_campaign/.env")

    if args.reset_state:
        save_state({})
        print("state reset (last_send cleared)")
        return 0

    ws = get_worksheet()
    channels = drafted_meetup_channels(ws)

    if not channels:
        log.info("queue empty — no drafted Meetup channels left")
        return 0

    state = load_state()
    if not args.force and not interval_elapsed(state):
        last = state.get("last_send")
        log.info("rate limit: last send at %s, interval %.1fh — skipping all",
                 last, SEND_INTERVAL_HOURS)
        return 0

    if args.dry_run:
        ch = channels[0]
        print(f"[DRY RUN] would send to {ch['channel_name']} ({ch['channel_id']})")
        print(f"[DRY RUN] message:\n{ch['copy']}\n")
        return 0

    # Ensure a browser with CDP is available (launch if not already up).
    launched = None
    if not cdp_ready(CDP_PORT, timeout=5):
        log.info("launching Chrome with profile %s", MEETUP_PROFILE_DIR)
        launched = launch_chrome(args.headless)
        if not cdp_ready(CDP_PORT, timeout=90):
            log.error("Chrome/CDP did not become ready")
            return 2

    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{CDP_PORT}")
            ctx = browser.contexts[0]
            page = ctx.pages[0] if ctx.pages else ctx.new_page()

            if not is_logged_in(page):
                msg = "Meetup session is logged out — manual re-seed required."
                log.error(msg)
                telegram_notify(f"🚨 send_next.py: {msg}")
                return 2

            failures = []
            for channel in channels:
                log.info("next channel: %s (%s) -> %s", channel["channel_id"], channel["channel_name"], channel["target_url"])
                ok = send_channel(ctx, channel)
                if ok:
                    mark_sent(ws, channel["channel_id"])
                    save_state({"last_send": now_iso()})
                    log.info("SENT %s -> %s", channel["channel_id"], channel["channel_name"])
                    telegram_notify(f"✅ sent Meetup DM to {channel['channel_name']} ({channel['channel_id']})")
                    return 0

                # Couldn't reach the recipient (e.g. they don't accept messages). Mark it
                # so it is never re-picked as 'drafted', then move on to the next channel
                # instead of retrying this one forever.
                reason = "send failed — recipient may not accept direct messages"
                mark_skipped(ws, channel["channel_id"], reason)
                log.warning("could not send %s (%s): %s; marked skipped, trying next",
                            channel["channel_id"], channel["channel_name"], reason)
                failures.append(channel["channel_id"])

                # Tidy up any message tabs opened for this attempt.
                for pg in list(ctx.pages):
                    if pg != page:
                        pg.close()

            log.error("no Meetup channel could be sent (all %d attempted): %s",
                      len(channels), ", ".join(failures))
            telegram_notify(f"🚨 send_next.py: no Meetup channel could be sent ({', '.join(failures)})")
            return 2
    finally:
        if launched is not None:
            launched.terminate()


if __name__ == "__main__":
    sys.exit(main())
