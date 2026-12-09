"""GeekWire event calendar (PRD 47).

The 2026 run was blocked by a reCAPTCHA.  The driver detects the challenge and
stops with the sentence a person needs; it never tries to solve or retry it.
"""

from __future__ import annotations

from typing import Any, Iterator, Mapping

from sgc.channels.base import Step, captcha_wall, fill_first
from sgc.channels.copy import listing_body, listing_title

TITLE_FIELDS = (
    "input[name=title]",
    "input[name*=title i]",
    "input[name*=event i]",
)
BODY_FIELDS = (
    "textarea[name=description]",
    "textarea[name*=description i]",
    "textarea[name*=details i]",
)


class GeekWireDriver:
    platform = "geekwire"
    needs = "captcha"
    start_url = "https://www.geekwire.com/calendar/"

    def run(
        self, page: Any, channel: Mapping[str, Any], facts: Any
    ) -> Iterator[Step]:
        page.goto(str(channel.get("target_url") or self.start_url))
        yield Step("running", "opened the GeekWire event calendar")
        if captcha_wall(page):
            path = page.stop_before_submit("geekwire-captcha")
            yield Step(
                "needs_human",
                "GeekWire shows a reCAPTCHA — finish this one in the browser.",
                screenshot=path,
            )
            return
        title = fill_first(page, TITLE_FIELDS, listing_title(facts))
        body = fill_first(page, BODY_FIELDS, listing_body(facts))
        if not (title or body):
            path = page.stop_before_submit("geekwire-form")
            yield Step(
                "needs_human",
                "GeekWire's event form did not have the fields this driver knows — "
                "the browser is open, finish this one by hand.",
                screenshot=path,
            )
            return
        yield Step("running", "filled the event title and description")
        path = page.stop_before_submit("geekwire")
        yield Step(
            "ready",
            "the GeekWire event is filled — check it in the Chrome window, then "
            "press the final button yourself.",
            screenshot=path,
        )
