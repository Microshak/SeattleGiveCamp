"""Meetup organizer messages, driven in Chrome and stopped short (PRD 48).

A Meetup group that allows messaging gets its composer filled and the browser
left open on the staged message.  A group whose notes say messaging is disabled
never reaches this driver: :func:`sgc.communities.action_for` sends the tile to
the manual path instead, and this module says so rather than trying.

Like every driver in this package it only navigates and fills; the person in
front of Chrome presses Send.
"""

from __future__ import annotations

from typing import Any, Iterator, Mapping

from sgc.channels.base import Step, fill_first, login_wall
from sgc.communities import messaging_disabled
from sgc.copywriter import channel_copy

MESSAGE_FIELDS = (
    "textarea[name=message]",
    "textarea[name*=message i]",
    "textarea[placeholder*=message i]",
    "div[contenteditable=true]",
)
LOGIN_MESSAGE = (
    "Meetup wants a sign-in — sign in in the Chrome window, then press Resume "
    "on this tile."
)


class MeetupDriver:
    """Fills a Meetup message box and stops; never sends."""

    platform = "meetup"
    needs = "message"

    def run(
        self, page: Any, channel: Mapping[str, Any], facts: Any
    ) -> Iterator[Step]:
        name = str(channel.get("name") or "the group")
        if messaging_disabled(channel):
            yield Step(
                "needs_human",
                f"Messaging is disabled on {name} — nothing was opened. Email the "
                "organizer from the tile instead.",
            )
            return
        target = str(channel.get("target_url") or "").strip()
        if not target:
            yield Step(
                "needs_human",
                f"{name} has no group URL on its channel record, so Chrome was "
                "not opened.",
            )
            return
        copy = channel_copy(channel, facts)
        page.goto(target)
        yield Step("running", f"opened {name}")
        if login_wall(page):
            path = page.stop_before_submit("meetup-signin")
            yield Step("needs_human", LOGIN_MESSAGE, screenshot=path)
            return
        filled = fill_first(page, MESSAGE_FIELDS, copy["text"])
        if not filled:
            path = page.stop_before_submit("meetup")
            yield Step(
                "needs_human",
                "Meetup did not show a message box on this page — open Messages "
                "in the Chrome window, paste the copy, and send it yourself.",
                screenshot=path,
            )
            return
        path = page.stop_before_submit("meetup")
        yield Step(
            "ready",
            "the message is staged in Chrome — read it, then press Send yourself.",
            screenshot=path,
        )
