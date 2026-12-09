"""Benevity corporate-volunteering listings (PRD 47).

The 2026 run needed a Benevity Causes login the console does not hold, so this
driver checks for the sign-in wall first and pauses there with the instruction.
When the profile is signed in, it fills the cause description and stops.
"""

from __future__ import annotations

from typing import Any, Iterator, Mapping

from sgc.channels.base import Step, fill_first, login_wall
from sgc.channels.copy import listing_body, listing_title

TITLE_FIELDS = (
    "input[name=title]",
    "input[name*=title i]",
    "input[name*=name i]",
)
BODY_FIELDS = (
    "textarea[name=description]",
    "textarea[name*=description i]",
    "textarea[name*=cause i]",
)


class BenevityDriver:
    platform = "benevity"
    needs = "login"
    start_url = "https://www.benevity.com/"

    def run(
        self, page: Any, channel: Mapping[str, Any], facts: Any
    ) -> Iterator[Step]:
        page.goto(str(channel.get("target_url") or self.start_url))
        yield Step("running", "opened Benevity")
        if login_wall(page):
            path = page.stop_before_submit("benevity-signin")
            yield Step(
                "needs_human",
                "Benevity needs a login — sign in in the Chrome window, then press "
                "Resume on this tile.",
                screenshot=path,
            )
            return
        title = fill_first(page, TITLE_FIELDS, listing_title(facts))
        body = fill_first(page, BODY_FIELDS, listing_body(facts))
        if not (title or body):
            path = page.stop_before_submit("benevity-form")
            yield Step(
                "needs_human",
                "Benevity's cause form did not have the fields this driver knows — "
                "the browser is open, finish this one by hand.",
                screenshot=path,
            )
            return
        yield Step("running", "filled the cause title and description")
        path = page.stop_before_submit("benevity")
        yield Step(
            "ready",
            "the Benevity cause is filled — check it in the Chrome window, then "
            "press the final button yourself.",
            screenshot=path,
        )
