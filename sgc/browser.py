"""A real-Chrome-over-CDP session for the listing drivers (PRD 47).

The console never launches a browser itself.  A human starts Chrome with a
remote-debugging port and a persistent profile (the technique already proven in
``Consulting/browser.py``); this module attaches to it with Playwright:

>>> session = connect()                     # http://127.0.0.1:9222 by default
>>> session.fill("input[name=title]", "…")
>>> path = session.stop_before_submit("idealist")

``stop_before_submit`` takes a screenshot and returns its path.  It is the last
thing a driver does: no control that sends, publishes or posts is ever clicked
here, and no function in this module clicks at all.  The person looking at the
Chrome window presses the final button.

When Chrome is not answering, :func:`connect` raises :class:`BrowserUnavailable`
with the command that starts it, so the tile shows a sentence rather than a 500.
The endpoint is checked before Playwright is imported or started.
"""

from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
from urllib.error import URLError
from urllib.request import urlopen
from urllib.parse import urlsplit

from sgc.config import REPO_ROOT

#: Where a running Chrome exposes its DevTools endpoint.  Override with
#: ``SGC_CHROME_CDP`` (for example ``http://127.0.0.1:9223``).
DEFAULT_CDP_URL = "http://127.0.0.1:9222"

DEFAULT_CHROME_BIN = "/usr/bin/google-chrome"
DEFAULT_PROFILE_DIR = "~/.config/sgc-listings"

PROBE_TIMEOUT_MS = 1500
NAV_TIMEOUT_MS = 30000

#: The one sentence §7.6 asks for, built from the endpoint.
UNAVAILABLE_PREFIX = "Chrome isn't running on :{port} — start it with:"


class BrowserUnavailable(RuntimeError):
    """Chrome is not answering on the CDP endpoint, or Playwright cannot attach."""


def cdp_url(value: Optional[str] = None) -> str:
    """Resolve the endpoint: argument, environment, then the local default."""
    chosen = (value or os.environ.get("SGC_CHROME_CDP") or DEFAULT_CDP_URL).strip()
    return chosen.rstrip("/")


def screenshot_dir() -> Path:
    """Screenshots are evidence under the git-ignored ``logs/`` directory."""
    override = os.environ.get("SGC_RUN_SCREENSHOT_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return REPO_ROOT / "logs" / "channel-runs"


def unavailable_message(target: Optional[str] = None) -> str:
    """The readable sentence the tile shows when Chrome is not running."""
    endpoint = cdp_url(target)
    parsed = urlsplit(endpoint)
    port = parsed.port or 9222
    chrome = os.environ.get("SGC_CHROME_BIN", "").strip() or DEFAULT_CHROME_BIN
    profile = os.environ.get("SGC_CHROME_PROFILE", "").strip() or DEFAULT_PROFILE_DIR
    return (
        f"{UNAVAILABLE_PREFIX.format(port=port)} {chrome} "
        f"--remote-debugging-port={port} --user-data-dir={profile} about:blank"
    )


def _probe(endpoint: str) -> None:
    """Ask the endpoint for ``/json/version``; raise the readable error."""
    try:
        parsed = urlsplit(endpoint)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise BrowserUnavailable(
                f"The CDP endpoint {endpoint!r} is not an http(s) URL. "
                "Set SGC_CHROME_CDP to the address Chrome printed."
            )
        with urlopen(endpoint + "/json/version", timeout=PROBE_TIMEOUT_MS / 1000):
            pass
    except BrowserUnavailable:
        raise
    except (URLError, OSError, ValueError):
        raise BrowserUnavailable(unavailable_message(endpoint)) from None


def _safe_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "-", name or "run").strip("-._")
    return cleaned or "run"


class BrowserSession:
    """One attached Chrome tab, plus the two actions a driver is allowed.

    ``goto``/``fill``/``exists``/``text`` delegate to the Playwright page so a
    driver reads naturally; the only imaging action is :meth:`screenshot`.
    """

    def __init__(self, playwright: Any, browser: Any, context: Any, page: Any) -> None:
        self._playwright = playwright
        self._browser = browser
        self._context = context
        self._page = page
        #: The last browser action, for tests and the run log ("screenshot").
        self.last_action = ""

    @property
    def page(self) -> Any:
        return self._page

    def new_page(self) -> Any:
        """Open another tab in the attached Chrome and return it."""
        return self._context.new_page()

    def goto(self, url: str) -> None:
        self.last_action = "goto"
        self._page.goto(url, wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)

    def fill(self, selector: str, text: str) -> None:
        self.last_action = "fill"
        self._page.fill(selector, text)

    def set_input_files(self, selector: str, paths: list[str]) -> None:
        """Attach local files to a file input (PRD 50's document library).

        Attaching is not sending: the input is populated, the form is not
        submitted.  No method in this module clicks.
        """
        self.last_action = "attach"
        self._page.set_input_files(selector, list(paths))

    def exists(self, selector: str) -> bool:
        try:
            return self._page.query_selector(selector) is not None
        except Exception:
            return False

    def text(self, selector: str) -> str:
        try:
            node = self._page.query_selector(selector)
            return str(node.inner_text() or "") if node is not None else ""
        except Exception:
            return ""

    def wait_for_timeout(self, milliseconds: int) -> None:
        self._page.wait_for_timeout(milliseconds)

    def screenshot(self, name: str) -> str:
        """Save one full-page PNG under ``logs/channel-runs`` and return its path."""
        directory = screenshot_dir()
        directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        path = directory / f"{stamp}-{_safe_name(name)}.png"
        self.last_action = "screenshot"
        self._page.screenshot(path=str(path), full_page=True)
        return str(path)

    def stop_before_submit(self, name: str = "listing") -> str:
        """Take the evidence screenshot and stop — never press the site's button."""
        return self.screenshot(f"{name}-filled")

    def close(self) -> None:
        """Disconnect Playwright; the human's Chrome window is left running."""
        try:
            self._browser.close()
        except Exception:
            pass
        try:
            self._playwright.stop()
        except Exception:
            pass


def connect(target: Optional[str] = None) -> BrowserSession:
    """Attach to the already-running Chrome, or raise :class:`BrowserUnavailable`.

    Nothing is launched: the profile, cookies and logins belong to the person
    who started Chrome, which is why the logged-in listing sites work at all.
    """
    endpoint = cdp_url(target)
    _probe(endpoint)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover - Playwright is in the venv
        raise BrowserUnavailable(
            f"Playwright is not installed in this Python: {exc}"
        ) from None

    playwright = None
    try:
        playwright = sync_playwright().start()
        browser = playwright.chromium.connect_over_cdp(endpoint)
    except Exception as exc:
        if playwright is not None:
            try:
                playwright.stop()
            except Exception:
                pass
        raise BrowserUnavailable(
            f"Chrome answered on {endpoint} but Playwright could not attach: {exc}"
        ) from None

    try:
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        page = context.pages[0] if context.pages else context.new_page()
    except Exception as exc:
        try:
            browser.close()
        finally:
            playwright.stop()
        raise BrowserUnavailable(
            f"Chrome is running but no tab could be opened: {exc}"
        ) from None
    return BrowserSession(playwright, browser, context, page)
