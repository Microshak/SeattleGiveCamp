"""Handshake university job board (PRD 47).

Handshake is behind a university account, so the driver pauses at the sign-in
wall with the exact instruction and stops.  Nothing is filled until the profile
is signed in.
"""

from __future__ import annotations

from typing import Any, Iterator, Mapping

from sgc.channels.base import Step, fill_first, login_wall
from sgc.channels.copy import listing_body, listing_title

TITLE_FIELDS = (
    "input[name=title]",
    "input[name*=title i]",
    "input[name*=position i]",
)
BODY_FIELDS = (
    "textarea[name=description]",
    "textarea[name*=description i]",
    "textarea[name*=details i]",
)


class HandshakeDriver:
    platform = "handshake"
    needs = "login"
    start_url = "https://joinhandshake.com/"

    def run(
        self, page: Any, channel: Mapping[str, Any], facts: Any
    ) -> Iterator[Step]:
        page.goto(str(channel.get("target_url") or self.start_url))
        yield Step("running", "opened Handshake")
        if login_wall(page):
            path = page.stop_before_submit("handshake-signin")
            yield Step(
                "needs_human",
                "Handshake needs a university login — sign in in the Chrome window, "
                "then press Resume on this tile.",
                screenshot=path,
            )
            return
        title = fill_first(page, TITLE_FIELDS, listing_title(facts))
        body = fill_first(page, BODY_FIELDS, listing_body(facts))
        if not (title or body):
            path = page.stop_before_submit("handshake-form")
            yield Step(
                "needs_human",
                "Handshake's posting form did not have the fields this driver knows "
                "— the browser is open, finish this one by hand.",
                screenshot=path,
            )
            return
        yield Step("running", "filled the posting title and description")
        path = page.stop_before_submit("handshake")
        yield Step(
            "ready",
            "the Handshake posting is filled — check it in the Chrome window, then "
            "press the final button yourself.",
            screenshot=path,
        )
