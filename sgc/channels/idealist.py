"""Idealist volunteer listings (PRD 47).

Fills the title and description, screenshots the finished form, and stops.  A
sign-in wall is a human step with a sentence, never a retry.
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
    "textarea[name*=details i]",
)


class IdealistDriver:
    platform = "idealist"
    needs = "form"
    start_url = "https://www.idealist.org/en/volunteer"

    def run(
        self, page: Any, channel: Mapping[str, Any], facts: Any
    ) -> Iterator[Step]:
        page.goto(str(channel.get("target_url") or self.start_url))
        yield Step("running", "opened the Idealist volunteer form")
        if login_wall(page):
            path = page.stop_before_submit("idealist-signin")
            yield Step(
                "needs_human",
                "Idealist wants a sign-in — sign in in the Chrome window, then "
                "press Resume on this tile.",
                screenshot=path,
            )
            return
        title = fill_first(page, TITLE_FIELDS, listing_title(facts))
        body = fill_first(page, BODY_FIELDS, listing_body(facts))
        if not (title or body):
            path = page.stop_before_submit("idealist-form")
            yield Step(
                "needs_human",
                "Idealist's form did not have the fields this driver knows — the "
                "browser is open, finish this one by hand.",
                screenshot=path,
            )
            return
        yield Step("running", "filled the title and the description")
        path = page.stop_before_submit("idealist")
        yield Step(
            "ready",
            "the Idealist listing is filled — check it in the Chrome window, then "
            "press the final button yourself.",
            screenshot=path,
        )
