"""The small contract every listing-site driver implements (PRD 47).

A driver is a generator of :class:`Step` values.  It navigates, fills fields,
and stops at :meth:`sgc.browser.BrowserSession.stop_before_submit`; it never
presses a control that sends, publishes or posts anything.  :func:`run_sequence`
wraps one driver, emits the opening step, and stops at the first terminal step
so a login wall or a captcha is a pause — not a retry loop.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterator, Mapping, Protocol, Sequence

from sgc.repo._util import utcnow

#: Every state the JSON endpoint can report.
RUN_STATES = ("queued", "running", "needs_human", "ready", "failed")

#: The states that end a run.  ``needs_human`` and ``ready`` both wait for a
#: person; ``failed`` is terminal too, so nothing retries on its own.
TERMINAL_STATES = frozenset({"needs_human", "ready", "failed"})

#: Markers that mean "this tab is not logged in".  Checked, never clicked.
LOGIN_MARKERS: tuple[str, ...] = (
    "input[type=password]",
    "form[action*=login i]",
    "a[href*=signin i]",
    "a[href*=login i]",
)

#: Markers that mean "a human has to clear a challenge".  Checked, never solved.
CAPTCHA_MARKERS: tuple[str, ...] = (
    "iframe[src*=recaptcha i]",
    "textarea[name=g-recaptcha-response]",
    "div.g-recaptcha",
    "div[class*=hcaptcha i]",
    "div#challenge-form",
)


@dataclass(frozen=True)
class Step:
    """One line in the run log, with the moment it happened."""

    state: str
    message: str
    at: datetime = field(default_factory=utcnow)
    screenshot: str = ""


class Driver(Protocol):
    """What :func:`run_sequence` and the runner need from a site driver."""

    platform: str
    needs: str

    def run(
        self, page: Any, channel: Mapping[str, Any], facts: Any
    ) -> Iterator[Step]: ...


def has_any(page: Any, selectors: Sequence[str]) -> bool:
    """True when the page has any selector; a driver probe never raises."""
    for selector in selectors:
        try:
            if page.exists(selector):
                return True
        except Exception:
            continue
    return False


def login_wall(page: Any) -> bool:
    """True when the tab looks signed out (password field or sign-in copy)."""
    if has_any(page, LOGIN_MARKERS):
        return True
    try:
        text = page.text("body").lower()
    except Exception:
        return False
    return "sign in" in text or "log in" in text


def captcha_wall(page: Any) -> bool:
    """True when the tab shows a challenge a person has to clear."""
    return has_any(page, CAPTCHA_MARKERS)


def fill_first(page: Any, selectors: Sequence[str], text: str) -> bool:
    """Fill the first selector that exists; False when the form is not there.

    Listing sites rename their fields; a driver that cannot find one says so
    instead of filling the wrong box.
    """
    for selector in selectors:
        try:
            if page.exists(selector):
                page.fill(selector, text)
                return True
        except Exception:
            continue
    return False


def run_sequence(
    driver: Driver, page: Any, channel: Mapping[str, Any], facts: Any
) -> Iterator[Step]:
    """The opening step, the driver's steps, and a stop at the first terminal one."""
    name = str(channel.get("name") or channel.get("channel_id") or driver.platform)
    yield Step("running", f"driving {name} — {driver.needs}")
    for step in driver.run(page, channel, facts):
        yield step
        if step.state in TERMINAL_STATES:
            return
    yield Step(
        "failed",
        f"The {driver.platform} driver ended without a result. Nothing was posted.",
    )
