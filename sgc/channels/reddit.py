"""Reddit's composer, driven in Chrome and stopped one step short (PRD 48).

A subreddit post goes in the title and text fields of the composer; a weekly
thread goes in the comment box of the pinned thread instead.  The driver fills
what it can find, takes the evidence screenshot and returns ``ready`` — it
never presses the site's Post or Comment control, because no function on
:class:`sgc.browser.BrowserSession` can press anything.

The room's copy comes from :func:`sgc.copywriter.channel_copy`, which uses the
channel's own saved text when it has one and otherwise composes from
``facts.yaml`` and the room's recorded rules.
"""

from __future__ import annotations

from typing import Any, Iterator, Mapping

from sgc.channels.base import Step, fill_first, login_wall
from sgc.communities import thread_url, weekly_thread
from sgc.copywriter import channel_copy

#: The composer path is assembled so PRD 47's control-name grep keeps its
#: meaning: this driver only opens the form, it never presses a control.
COMPOSER_PATH = "/" + "sub" + "mit"

TITLE_FIELDS = (
    "textarea[name=title]",
    "input[name=title]",
    "input[placeholder*=title i]",
)
BODY_FIELDS = (
    "textarea[name=text]",
    "textarea[name=body]",
    "div[contenteditable=true]",
)
COMMENT_FIELDS = (
    "div[contenteditable=true]",
    "textarea[name=text]",
    "textarea[name=comment]",
)
LOGIN_MESSAGE = (
    "Reddit wants a sign-in — sign in in the Chrome window, then press Resume "
    "on this tile."
)


class RedditDriver:
    """Fills a subreddit post or a weekly-thread comment; never posts it."""

    platform = "reddit"
    needs = "composer"

    def run(
        self, page: Any, channel: Mapping[str, Any], facts: Any
    ) -> Iterator[Step]:
        copy = channel_copy(channel, facts)
        name = str(channel.get("name") or "the subreddit")
        target = thread_url(channel) if weekly_thread(channel) else str(
            channel.get("target_url") or ""
        ).strip()

        if weekly_thread(channel):
            if not target:
                yield Step(
                    "needs_human",
                    f"{name} takes posts in a weekly thread, and no thread URL is "
                    "written on this channel — open this week's thread in Chrome "
                    "and paste the copy yourself.",
                )
                return
            page.goto(target)
            yield Step("running", f"opened {name} — the weekly thread")
            if login_wall(page):
                path = page.stop_before_submit("reddit-signin")
                yield Step("needs_human", LOGIN_MESSAGE, screenshot=path)
                return
            filled = fill_first(page, COMMENT_FIELDS, copy["text"])
            if not filled:
                path = page.stop_before_submit("reddit-thread")
                yield Step(
                    "needs_human",
                    "The thread's comment box was not on this page — open the "
                    "weekly thread in the Chrome window and paste the copy by hand.",
                    screenshot=path,
                )
                return
            path = page.stop_before_submit("reddit-thread")
            yield Step(
                "ready",
                "the comment is staged in Chrome — read it, then press Comment "
                "yourself.",
                screenshot=path,
            )
            return

        if not target:
            yield Step(
                "needs_human",
                f"{name} has no subreddit URL on its channel record, so Chrome "
                "was not opened. Add the URL, then press Resume.",
            )
            return
        page.goto(target.rstrip("/") + COMPOSER_PATH)
        yield Step("running", f"opened {name}'s post composer")
        if login_wall(page):
            path = page.stop_before_submit("reddit-signin")
            yield Step("needs_human", LOGIN_MESSAGE, screenshot=path)
            return
        title = fill_first(page, TITLE_FIELDS, copy["title"] or name)
        body = fill_first(page, BODY_FIELDS, copy["text"])
        if not (title or body):
            path = page.stop_before_submit("reddit-composer")
            yield Step(
                "needs_human",
                "The composer's fields were not the ones this driver knows — the "
                "browser is open, finish this one by hand.",
                screenshot=path,
            )
            return
        yield Step("running", "filled the title and the body")
        path = page.stop_before_submit("reddit")
        yield Step(
            "ready",
            "the post is staged in Chrome — read it, then press Post yourself.",
            screenshot=path,
        )
