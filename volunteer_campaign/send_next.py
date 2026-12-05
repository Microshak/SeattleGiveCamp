#!/usr/bin/env python3
"""Autonomous Meetup volunteer-recruitment sender (MongoDB queue).

Claims the next ``drafted`` Meetup channel from the ``channels`` collection,
sends the DM with the existing persistent Chrome profile, and leaves the
channel ``sent``.  A failed browser step rolls the claim back to ``drafted`` and
records the reason, so a crash can under-send but never double-send.

Usage:
  python3 send_next.py --dry-run
  python3 send_next.py
  python3 send_next.py --force --headless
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
from datetime import datetime, timezone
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


MEETUP_PROFILE_DIR = _env("MEETUP_PROFILE_DIR", "./.profiles/meetup")
_mp = Path(MEETUP_PROFILE_DIR)
if not _mp.is_absolute():
    _mp = (PROJECT_ROOT / _mp).resolve()
MEETUP_PROFILE_DIR = str(_mp)
CDP_PORT = int(_env("CDP_PORT", "9222"))
SEND_INTERVAL_HOURS = float(_env("AUTOPOST_RATE_LIMIT_HOURS", _env("SEND_INTERVAL_HOURS", "12")))
LOG_DIR = REPO_ROOT / "logs"
LOG_FILE = LOG_DIR / "meetup_send.log"
TELEGRAM_BOT_TOKEN = _env("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = _env("TELEGRAM_CHAT_ID")

LOG_DIR.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(LOG_FILE)],
)
log = logging.getLogger("send_next")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def plain_text(copy: str) -> str:
    return re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\2", copy or "").strip()


def candidates() -> list[dict]:
    items = []
    for item in _db.channel_list(status="drafted", platform="meetup"):
        target = item.get("target_url", "")
        copy = plain_text((item.get("copy") or {}).get("text", ""))
        if not target.startswith("https://www.meetup.com/"):
            log.warning("channel %s has no meetup target_url; skipping", item.get("channel_id"))
            continue
        if not copy:
            continue
        items.append(
            {
                "channel_id": item["channel_id"],
                "channel_name": item.get("name", ""),
                "target_url": target,
                "copy": copy,
            }
        )
    return items


def next_channel() -> dict | None:
    items = candidates()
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


def is_logged_in(page) -> bool:
    page.goto("https://www.meetup.com/home/", wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(4000)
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
    msg_page.locator('button[aria-label="Send a message..."]:visible').first.click()
    msg_page.wait_for_timeout(4000)
    return not ta.input_value().strip()


def main() -> int:
    parser = argparse.ArgumentParser(description="Send the next Meetup volunteer-recruitment DM")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--reset-state", action="store_true", help="deprecated: state is in runs")
    args = parser.parse_args()

    if args.reset_state:
        print("state is stored in the runs collection; no JSON state file exists")
        return 0

    channel = next_channel()
    if channel is None:
        log.info("queue empty — no drafted Meetup channels with copy")
        return 0

    if not args.force and not _db.interval_elapsed("meetup_send", SEND_INTERVAL_HOURS):
        log.info("rate limit: last send was under %.1fh ago — skipping", SEND_INTERVAL_HOURS)
        return 0

    if args.dry_run:
        print(f"[DRY RUN] would send to {channel['channel_name']} ({channel['channel_id']})")
        print(f"[DRY RUN] message:\n{channel['copy']}\n")
        return 0

    claimed = _db.claim_next("meetup")
    if claimed is None:
        log.info("queue empty after claim")
        return 0
    channel = {
        "channel_id": claimed["channel_id"],
        "channel_name": claimed.get("name", ""),
        "target_url": claimed.get("target_url", ""),
        "copy": plain_text((claimed.get("copy") or {}).get("text", "")),
    }
    run_id = _db.start_run("meetup_send", {"channel_id": channel["channel_id"]})
    launched = None
    try:
        if not cdp_ready(CDP_PORT, timeout=5):
            log.info("launching Chrome with profile %s", MEETUP_PROFILE_DIR)
            launched = launch_chrome(args.headless)
            if not cdp_ready(CDP_PORT, timeout=90):
                log.error("Chrome/CDP did not become ready")
                _db.rollback(channel["channel_id"], "Chrome/CDP did not become ready")
                _db.finish_run(run_id, "failed", {"sent": 0}, "Chrome/CDP not ready")
                return 2

        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{CDP_PORT}")
            ctx = browser.contexts[0]
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            if not is_logged_in(page):
                msg = "Meetup session is logged out — manual re-seed required."
                log.error(msg)
                _db.rollback(channel["channel_id"], msg)
                _db.finish_run(run_id, "failed", {"sent": 0}, msg)
                telegram_notify(f"🚨 send_next.py: {msg}")
                return 2
            ok = send_channel(ctx, channel)
            if not ok:
                reason = "send failed — recipient may not accept direct messages"
                _db.rollback(channel["channel_id"], reason)
                _db.finish_run(run_id, "failed", {"sent": 0}, reason)
                return 2
            _db.finish_run(run_id, "ok", {"sent": 1})
            log.info("SENT %s -> %s", channel["channel_id"], channel["channel_name"])
            telegram_notify(f"✅ sent Meetup DM to {channel['channel_name']} ({channel['channel_id']})")
            return 0
    finally:
        if launched is not None:
            launched.terminate()


if __name__ == "__main__":
    sys.exit(main())
