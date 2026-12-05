#!/usr/bin/env python3
"""Autonomous Reddit volunteer-recruitment poster (MongoDB queue).

Reads title/body from ``channels.copy`` (never a markdown file), claims the next
drafted Reddit channel, and posts it with the persistent Chrome profile.  A
failed browser step rolls the claim back to ``drafted``.

Usage:
  python3 reddit_post.py --dry-run
  python3 reddit_post.py
  python3 reddit_post.py --channel reddit-r-hackathons
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

load_dotenv(PROJECT_ROOT / ".env", override=False)

from volunteer_campaign import _db  # noqa: E402


def _env(key: str, default: str = "") -> str:
    return os.getenv(key, default).strip()


REDDIT_PROFILE_DIR = _env("REDDIT_PROFILE_DIR", "./.profiles/reddit")
_rp = Path(REDDIT_PROFILE_DIR)
if not _rp.is_absolute():
    _rp = (PROJECT_ROOT / _rp).resolve()
REDDIT_PROFILE_DIR = str(_rp)
CDP_PORT = int(_env("REDDIT_CDP_PORT", "9223"))
SEND_INTERVAL_HOURS = float(_env("AUTOPOST_RATE_LIMIT_HOURS", _env("SEND_INTERVAL_HOURS", "12")))
LOG_DIR = REPO_ROOT / "logs"
LOG_FILE = LOG_DIR / "reddit_post.log"
TELEGRAM_BOT_TOKEN = _env("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = _env("TELEGRAM_CHAT_ID")

LOG_DIR.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(LOG_FILE)],
)
log = logging.getLogger("reddit_post")


def subreddit_from_url(url: str) -> str:
    match = re.search(r"reddit\.com/r/([^/]+)", url or "")
    return match.group(1) if match else ""


def candidates(only_channel: str | None = None) -> list[dict]:
    items = []
    for item in _db.channel_list(status="drafted", platform="reddit"):
        if only_channel and item.get("channel_id") != only_channel:
            continue
        subreddit = subreddit_from_url(item.get("target_url", ""))
        if not subreddit:
            log.warning("channel %s has no reddit target_url; skipping", item.get("channel_id"))
            continue
        title, body = _db.title_body(item)
        if not title or not body:
            log.warning("channel %s has no copy.title/body; skipping", item.get("channel_id"))
            continue
        items.append(
            {
                "channel_id": item["channel_id"],
                "channel_name": item.get("name", ""),
                "target_url": item.get("target_url", ""),
                "subreddit": subreddit,
                "title": title,
                "body": body,
            }
        )
    return items


def find_next_channel(only_channel: str | None = None) -> dict | None:
    items = candidates(only_channel)
    return items[0] if items else None


def telegram_notify(text: str) -> None:
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
            json={"chat_id": TELEGRAM_CHAT_ID, "text": text},
            timeout=10,
        )
    except Exception as exc:
        log.warning("telegram notify failed: %s", exc)


def cdp_ready(port: int, timeout: float = 60.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if requests.get(f"http://127.0.0.1:{port}/json/version", timeout=2).status_code == 200:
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
    submit = page.locator("button[type='submit']:visible").first
    submit.scroll_into_view_if_needed()
    submit.click()
    page.wait_for_timeout(6000)
    return "/comments/" in page.url


def main() -> int:
    parser = argparse.ArgumentParser(description="Post the next Reddit volunteer-recruitment text post")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--channel")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args()

    channel = find_next_channel(args.channel)
    if channel is None:
        log.info("queue empty — no drafted Reddit channel with title+body")
        return 0
    if not args.force and not _db.interval_elapsed("reddit_post", SEND_INTERVAL_HOURS):
        log.info("rate limit: last post was under %.1fh ago — skipping", SEND_INTERVAL_HOURS)
        return 0

    log.info("next channel: %s (%s) -> r/%s", channel["channel_id"], channel["channel_name"], channel["subreddit"])
    if args.dry_run:
        print(f"[DRY RUN] r/{channel['subreddit']} ({channel['channel_id']})")
        print(f"[DRY RUN] TITLE: {channel['title']}\n")
        print(f"[DRY RUN] BODY:\n{channel['body']}\n")
        return 0

    claimed = _db.claim_next("reddit", only_channel=args.channel)
    if claimed is None:
        log.info("queue empty after claim")
        return 0
    run_id = _db.start_run("reddit_post", {"channel_id": channel["channel_id"]})
    launched = None
    try:
        if not cdp_ready(CDP_PORT, timeout=5):
            log.info("launching Chrome with profile %s", REDDIT_PROFILE_DIR)
            launched = launch_chrome(args.headless)
            if not cdp_ready(CDP_PORT, timeout=90):
                log.error("Chrome/CDP did not become ready")
                _db.rollback(channel["channel_id"], "Chrome/CDP did not become ready")
                _db.finish_run(run_id, "failed", {"posted": 0}, "Chrome/CDP not ready")
                return 2

        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{CDP_PORT}")
            ctx = browser.contexts[0]
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            if not is_logged_in(page):
                msg = "Reddit session is logged out — manual re-seed required."
                log.error(msg)
                _db.rollback(channel["channel_id"], msg)
                _db.finish_run(run_id, "failed", {"posted": 0}, msg)
                telegram_notify(f"🚨 reddit_post.py: {msg}")
                return 2
            if not post_channel(ctx, channel):
                reason = "post failed — no /comments/ redirect"
                _db.rollback(channel["channel_id"], reason)
                _db.finish_run(run_id, "failed", {"posted": 0}, reason)
                return 2
            _db.finish_run(run_id, "ok", {"posted": 1})
            log.info("POSTED r/%s -> %s", channel["subreddit"], channel["channel_id"])
            telegram_notify(f"✅ posted to r/{channel['subreddit']} ({channel['channel_id']})")
            return 0
    finally:
        if launched is not None:
            launched.terminate()


if __name__ == "__main__":
    sys.exit(main())
