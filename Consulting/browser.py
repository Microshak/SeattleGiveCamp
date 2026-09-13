#!/usr/bin/env python3
"""Launch REAL Google Chrome as a normal process (no automation flags) and
attach Playwright over CDP — the chrome-devtools-mcp technique.

Why: Playwright's own launch adds `--enable-automation` / `navigator.webdriver`,
which (a) trips Cloudflare challenges and (b) makes Google refuse sign-in
("This browser or app may not be secure"). A subprocess-launched Chrome with a
remote-debugging port has neither problem, and its profile (cookies, logins)
persists across runs.
"""
import json
import os
import signal
import subprocess
import time
import urllib.request

from playwright.sync_api import sync_playwright

CHROME_BIN = "/usr/bin/google-chrome"
DEFAULT_PORT = 9223


def launch_human_chrome(profile_dir, port=DEFAULT_PORT, url="about:blank"):
    """Start real Chrome on `profile_dir`; return (browser, page, proc).

    `browser` is a Playwright browser connected over CDP; `page` is a usable
    tab; `proc` is the Chrome process handle for cleanup via stop().
    """
    cmd = [
        CHROME_BIN,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--window-size=1600,1000",
        url,
    ]
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )

    endpoint = f"http://127.0.0.1:{port}"
    for _ in range(60):  # up to ~30 s for Chrome to come up
        try:
            with urllib.request.urlopen(endpoint + "/json/version", timeout=2) as r:
                json.load(r)
            break
        except Exception:
            time.sleep(0.5)
    else:
        proc.terminate()
        raise RuntimeError("Chrome did not expose a CDP endpoint in time")

    pw = sync_playwright().start()
    browser = pw.chromium.connect_over_cdp(endpoint)
    ctx = browser.contexts[0]
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    return browser, page, proc


def stop(browser, proc):
    """Disconnect Playwright and terminate the Chrome process group."""
    try:
        browser.close()
    except Exception:
        pass
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except Exception:
        pass
