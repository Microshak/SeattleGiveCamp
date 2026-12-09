"""VolunteerMatch listings (PRD 47).

VolunteerMatch now redirects into Idealist, so the driver uses the same field
names and treats the org sign-in as a human step.  It stops before the final
button with a screenshot.
"""

from __future__ import annotations

from typing import Any, Iterator, Mapping

from sgc.channels.base import Step, fill_first, login_wall
from sgc.channels.copy import listing_body, listing_title

TITLE_FIELDS = (
    "input[name=title]",
    "input[name*=title i]",
    "input[placeholder*=title i]",
)
BODY_FIELDS = (
    "textarea[name=description]",
    "textarea[name*=description i]",
    "textarea[name*=opportunity i]",
)


class VolunteerMatchDriver:
    platform = "volunteermatch"
    needs = "form"
    start_url = "https://www.volunteermatch.org/"

    def run(
        self, page: Any, channel: Mapping[str, Any], facts: Any
    ) -> Iterator[Step]:
        page.goto(str(channel.get("target_url") or self.start_url))
        yield Step("running", "opened VolunteerMatch")
        if login_wall(page):
            path = page.stop_before_submit("volunteermatch-signin")
            yield Step(
                "needs_human",
                "VolunteerMatch wants the organization sign-in — sign in in the "
                "Chrome window, then press Resume on this tile.",
                screenshot=path,
            )
            return
        title = fill_first(page, TITLE_FIELDS, listing_title(facts))
        body = fill_first(page, BODY_FIELDS, listing_body(facts))
        if not (title or body):
            path = page.stop_before_submit("volunteermatch-form")
            yield Step(
                "needs_human",
                "VolunteerMatch's form did not have the fields this driver knows "
                "— the browser is open, finish this one by hand.",
                screenshot=path,
            )
            return
        yield Step("running", "filled the opportunity title and description")
        path = page.stop_before_submit("volunteermatch")
        yield Step(
            "ready",
            "the VolunteerMatch listing is filled — check it in the Chrome window, "
            "then press the final button yourself.",
            screenshot=path,
        )
