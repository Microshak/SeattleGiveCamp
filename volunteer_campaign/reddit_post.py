#!/usr/bin/env python3
"""
reddit_post.py — autonomous Reddit volunteer-recruitment poster (text posts).

Posts the next "drafted" Reddit channel as a text post on old Reddit, using a
persistent, already-logged-in Chrome profile. Enforces a minimum interval
between posts and detects a logged-out session (stops instead of retry-looping).

Title + body are read from the channel's markdown file in `outreach/`, using
the convention:

    ## Title
    <post title>

    ## Body
    <post body>

Standalone script — no DeepSeek Harness required. Run it directly or on a cron.

Usage:
  python3 reddit_post.py                 # post next drafted Reddit channel
  python3 reddit_post.py --dry-run       # show title/body, no browser, no post
  python3 reddit_post.py --channel reddit-r-hackathon  # post a specific channel
  python3 reddit_post.py --force         # ignore the rate-limit interval
  python3 reddit_post.py --headless      # run Chrome headless

Exit codes:
  0 = posted, or nothing to do (queue empty / interval not elapsed)
  2 = logged out or another hard failure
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

PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent
load_dotenv(PROJECT_ROOT / ".env")


def _env(key, default=""):
    return os.getenv(key, default).strip()


SHEET_URL = _env("GOOGLE_SHEET_URL")
SERVICE_ACCOUNT_FILE = _env("SERVICE_ACCOUNT_FILE")
TAB_NAME = _env("VOLUNTEER_CHANNELS_TAB", "Volunteer Channels")
REDDIT_PROFILE_DIR = _env("REDDIT_PROFILE_DIR", "./.profiles/reddit")
_p = Path(REDDIT_PROFILE_DIR)
if not _p.is_absolute():
    _p = (PROJECT_ROOT / _p).resolve()
REDDIT_PROFILE_DIR = str(_p)

CDP_PORT = int(_env("REDDIT_CDP_PORT", "9223"))
SEND_INTERVAL_HOURS = float(_env("AUTOPOST_RATE_LIMIT_HOURS", _env("SEND_INTERVAL_HOURS", "12")))
LOG_DIR = REPO_ROOT / "logs"
LOG_FILE = LOG_DIR / "reddit_post.log"
STATE_FILE = LOG_DIR / "reddit_send_state.json"
TELEGRAM_BOT_TOKEN = _env("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = _env("TELEGRAM_CHAT_ID")
OUTREACH_DIR = PROJECT_ROOT / "outreach"

HEADERS = [
    "channel_id", "channel_name", "platform", "target_url",
    "tracked_link", "copy", "status", "posted_at", "notes", "clicks_signups",
]
COL = {name: i for i, name in enumerate(HEADERS)}

LOG_DIR.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(LOG_FILE)],
)
log = logging.getLogger("reddit_post")


# ── helpers ──────────────────────────────────────────────────────────────────
def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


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


def parse_title_body(md_text: str):
    """Extract the '## Title' and '## Body' sections from a channel .md file."""
    title = None
    body = None
    tm = re.search(r"## Title\s*\n(.*?)(?=\n## |\Z)", md_text, re.DOTALL)
    bm = re.search(r"## Body\s*\n(.*?)(?=\n## |\Z)", md_text, re.DOTALL)
    if tm:
        title = tm.group(1).strip()
    if bm:
        body = bm.group(1).strip()
    return title, body


def subreddit_from_url(url: str) -> str:
    m = re.search(r"reddit\.com/r/([^/]+)", url)
    return m.group(1) if m else ""


def find_next_channel(ws: gspread.Worksheet, only_channel=None):
    for row in ws.get_all_values()[1:]:
        if not row or not row[0]:
            continue
        if row[COL["platform"]] != "reddit":
            continue
        if row[COL["status"]] != "drafted":
            continue
        if only_channel and row[0] != only_channel:
            continue
        target_url = row[COL["target_url"]] if len(row) > COL["target_url"] else ""
        sub = subreddit_from_url(target_url)
        if not sub:
            log.warning("channel %s has no reddit target_url; skipping", row[0])
            continue
        md_file = OUTREACH_DIR / f"{row[0]}.md"
        title, body = (None, None)
        if md_file.exists():
            text = md_file.read_text()
            title, body = parse_title_body(text)
            if not title and "## Comment" in text:
                # Weekly-thread comment channel — handled by reddit_comment.py, not a top-level post.
                continue
        if not title or not body:
            log.warning("channel %s missing '## Title'/'## Body' in %s; skipping", row[0], md_file.name)
            continue
        return {
            "channel_id": row[0],
            "channel_name": row[COL["channel_name"]],
            "target_url": target_url,
            "subreddit": sub,
            "title": title,
            "body": body,
        }
    return None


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
    return (datetime.now(timezone.utc) - last_dt).total_seconds() / 3600 >= SEND_INTERVAL_HOURS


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


# ── Chrome lifecycle ─────────────────────────────────────────────────────────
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
        f"--user-data-dir={REDDIT_PROFILE_DIR}",
        f"--remote-debugging-port={CDP_PORT}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-crash-reporter",
        "about:blank",
    ]
    if headless:
        args.append("--headless=new")
    return subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ── Reddit actions ───────────────────────────────────────────────────────────
def is_logged_in(page) -> bool:
    page.goto("https://old.reddit.com/user/me/", wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(4000)
    return "/user/" in page.url and "/user/me/" not in page.url


def post_channel(ctx, channel: dict) -> bool:
    page = ctx.pages[0]
    url = f"https://old.reddit.com/r/{channel['subreddit']}/submit?selftext=true"
    page.goto(url, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(4000)

    page.fill('textarea[name="title"]', channel["title"])
    page.wait_for_timeout(500)
    page.fill('textarea[name="text"]', channel["body"])
    page.wait_for_timeout(500)

    # Old Reddit renders a second, hidden `type=submit` "save" button; pick the
    # visible one (`button.btn` / `:visible`) so we click the real submit control.
    submit = page.locator("button[type='submit']:visible").first
    submit.scroll_into_view_if_needed()
    submit.click()
    page.wait_for_timeout(6000)

    # Success = landed on the new post's comments page.
    return "/comments/" in page.url


def mark_sent(ws: gspread.Worksheet, channel_id: str) -> None:
    values = ws.get_all_values()
    for i, r in enumerate(values):
        if r and r[0] == channel_id:
            ws.update_cell(i + 1, COL["status"] + 1, "sent")
            ws.update_cell(i + 1, COL["posted_at"] + 1, now_iso())
            break


# ── main ─────────────────────────────────────────────────────────────────────
def main() -> int:
    ap = argparse.ArgumentParser(description="Post the next Reddit volunteer-recruitment text post")
    ap.add_argument("--dry-run", action="store_true", help="show title/body, no browser, no post")
    ap.add_argument("--channel", help="post a specific channel_id")
    ap.add_argument("--force", action="store_true", help="ignore the rate-limit interval")
    ap.add_argument("--headless", action="store_true", help="run Chrome headless")
    args = ap.parse_args()

    if not SHEET_URL or not SERVICE_ACCOUNT_FILE:
        sys.exit("Set GOOGLE_SHEET_URL and SERVICE_ACCOUNT_FILE in volunteer_campaign/.env")

    ws = get_worksheet()
    channel = find_next_channel(ws, args.channel)

    if channel is None:
        log.info("queue empty — no drafted Reddit channel with a title+body ready")
        return 0

    state = load_state()
    if not args.force and not interval_elapsed(state):
        log.info("rate limit: last post at %s, interval %.1fh — skipping %s",
                 state.get("last_send"), SEND_INTERVAL_HOURS, channel["channel_id"])
        return 0

    log.info("next channel: %s (%s) -> r/%s", channel["channel_id"], channel["channel_name"], channel["subreddit"])

    if args.dry_run:
        print(f"[DRY RUN] r/{channel['subreddit']} ({channel['channel_id']})")
        print(f"[DRY RUN] TITLE: {channel['title']}\n")
        print(f"[DRY RUN] BODY:\n{channel['body']}\n")
        return 0

    launched = None
    if not cdp_ready(CDP_PORT, timeout=5):
        log.info("launching Chrome with profile %s", REDDIT_PROFILE_DIR)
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
                msg = "Reddit session is logged out — manual re-seed required."
                log.error(msg)
                telegram_notify(f"🚨 reddit_post.py: {msg}")
                return 2

            ok = post_channel(ctx, channel)
            if not ok:
                log.error("post may have failed for %s — no /comments/ redirect", channel["channel_id"])
                return 2

            mark_sent(ws, channel["channel_id"])
            save_state({"last_send": now_iso()})
            log.info("POSTED r/%s -> %s", channel["subreddit"], channel["channel_id"])
            telegram_notify(f"✅ posted to r/{channel['subreddit']} ({channel['channel_id']})")
            return 0
    finally:
        if launched is not None:
            launched.terminate()


if __name__ == "__main__":
    sys.exit(main())
