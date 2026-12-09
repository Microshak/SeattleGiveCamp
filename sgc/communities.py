"""The community action matrix (PRD 48).

A community row is a room: a subreddit, a Meetup group, a Discord server, a
LinkedIn group or a Slack-style community stored as ``platform = "other"``.
The console can only drive two of them, and this module says which — plus, for
the rest, the sentence that explains why the room is the person's to do.

Everything here is a pure function over a channel document.  No Mongo, no
browser, no HTTP: the route, the store and the tests share one answer to "what
does this tile offer?".

The rules come from ``channels.notes`` — the free-form rules text whoever read
the room wrote down.  They are read, never guessed: a room is only treated as a
weekly thread when its notes say so, and messaging is only treated as disabled
when its notes say so.
"""

from __future__ import annotations

import re
from typing import Any, Mapping, Optional, Sequence

#: The platforms this screen owns.  ``slack`` is not in ``sgc.enums``; a Slack
#: community is stored as ``other`` and gets the same manual treatment.
COMMUNITY_PLATFORMS: tuple[str, ...] = (
    "reddit",
    "meetup",
    "discord",
    "linkedin",
    "other",
)

PLATFORM_LABELS: dict[str, str] = {
    "reddit": "Reddit",
    "meetup": "Meetup",
    "discord": "Discord",
    "linkedin": "LinkedIn",
    "other": "Community",
}

#: The segmented filter, in the design's order.  ``Other`` is LinkedIn groups
#: plus anything stored as ``other`` (Slack communities included).
FILTERS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("all", "All", COMMUNITY_PLATFORMS),
    ("reddit", "Reddit", ("reddit",)),
    ("meetup", "Meetup", ("meetup",)),
    ("discord", "Discord", ("discord",)),
    ("other", "Other", ("linkedin", "other")),
)

ACTIONS: tuple[str, ...] = ("post_reddit", "dm_meetup", "manual_steps")

ACTION_LABELS: dict[str, str] = {
    "post_reddit": "Draft & post",
    "dm_meetup": "Draft & send",
    "manual_steps": "Steps",
}

MARK_STATUSES: tuple[str, ...] = ("posted", "rejected", "skipped")

#: The statuses a person can record, in the design's vocabulary.
STATUS_LABELS: dict[str, str] = {
    "posted": "Marked posted",
    "rejected": "Marked rejected",
    "skipped": "Marked skipped",
}

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_HASHTAG_RE = re.compile(r"#[A-Za-z0-9_-]{2,}")
_COMMENT_URL_RE = re.compile(r"https?://\S+/comments/\S+")

_MESSAGING_OFF = (
    "messaging disabled",
    "messaging is disabled",
    "messaging was disabled",
    "messages disabled",
    "messages are disabled",
    "messaging off",
    "messaging is turned off",
    "dm disabled",
    "dms disabled",
)


def notes_text(channel: Mapping[str, Any]) -> str:
    """Every note on the channel as one searchable string.

    ``notes`` is an array of ``{text, at, by}`` items; some imported rows also
    carry a plain string, so both shapes are read.
    """
    notes = channel.get("notes") or []
    parts: list[str] = []
    if isinstance(notes, str):
        parts.append(notes)
    elif isinstance(notes, Sequence):
        for item in notes:
            if isinstance(item, Mapping):
                parts.append(str(item.get("text") or ""))
            elif isinstance(item, str):
                parts.append(item)
    return "\n".join(part for part in parts if part).strip()


def is_community(channel: Mapping[str, Any]) -> bool:
    """True for a row this screen owns."""
    return str(channel.get("platform") or "") in COMMUNITY_PLATFORMS


def platform_label(platform: str) -> str:
    return PLATFORM_LABELS.get(platform, platform.replace("_", " ").title())


def platforms_for(key: str) -> tuple[str, ...]:
    """The platforms a filter key covers; an unknown key falls back to all."""
    for name, _label, platforms in FILTERS:
        if name == key:
            return platforms
    return COMMUNITY_PLATFORMS


def filter_label(key: str) -> str:
    for name, label, _platforms in FILTERS:
        if name == key:
            return label
    return "All"


def messaging_disabled(channel: Mapping[str, Any]) -> bool:
    """True when the room's own notes say it cannot be messaged."""
    text = notes_text(channel).lower()
    return any(phrase in text for phrase in _MESSAGING_OFF)


def weekly_thread(channel: Mapping[str, Any]) -> bool:
    """True when the room's notes say posts belong in a recurring thread."""
    text = notes_text(channel).lower()
    return "weekly thread" in text or "weekly pinned" in text or "weekly post" in text


def no_links(channel: Mapping[str, Any]) -> bool:
    """True when the room's notes say a link in the body gets the post removed."""
    text = notes_text(channel).lower()
    return "no links" in text or "without links" in text or "link in body" in text


def organizer_email(channel: Mapping[str, Any]) -> str:
    """The first email address written in the room's notes, or ``""``.

    Never synthesised: a Meetup group with no address in its notes gets a
    ``mailto:`` draft with the recipient left for the person to fill in.
    """
    match = _EMAIL_RE.search(notes_text(channel))
    return match.group(0) if match else ""


def thread_url(channel: Mapping[str, Any]) -> str:
    """The thread URL from the notes when one is written down, else the target.

    The console does not scrape a subreddit to find this week's thread; if the
    URL is not in the record, the target (the sub itself) is the honest place
    to open.
    """
    match = _COMMENT_URL_RE.search(notes_text(channel))
    if match:
        return match.group(0).rstrip(").,")
    return str(channel.get("target_url") or "").strip()


def hashtag(channel: Mapping[str, Any]) -> str:
    """A ``#channel`` written in the notes, else ``""``."""
    match = _HASHTAG_RE.search(notes_text(channel))
    return match.group(0) if match else ""


def action_for(channel: Mapping[str, Any]) -> str:
    """The one action this room's tile offers.

    ``post_reddit``  Reddit's composer, driven in Chrome and stopped short.
    ``dm_meetup``    a Meetup organizer message, driven the same way.
    ``manual_steps`` everything else: the steps and the copy, done by hand.
    """
    platform = str(channel.get("platform") or "")
    if platform == "reddit":
        return "post_reddit"
    if platform == "meetup" and not messaging_disabled(channel):
        return "dm_meetup"
    return "manual_steps"


def why_manual(channel: Mapping[str, Any]) -> str:
    """The honest sentence for a tile that has no automation."""
    platform = str(channel.get("platform") or "")
    if platform == "meetup" and messaging_disabled(channel):
        return (
            "Messaging is disabled on this Meetup group — email the organizer "
            "instead."
        )
    if platform == "discord":
        return (
            "Discord has no bot in this server — join, read the rules channel, "
            "then post by hand."
        )
    if platform == "linkedin":
        return (
            "LinkedIn groups have no posting API — open the group and post the "
            "copy by hand."
        )
    if platform == "other":
        return (
            "This community has no automation — open it, read its rules, and "
            "post the copy by hand."
        )
    if platform == "reddit":
        return "Reddit needs a person in the composer — the draft is yours to post."
    return "No automation is wired for this room — post the copy by hand."


def manual_steps(channel: Mapping[str, Any]) -> list[str]:
    """The numbered steps the mockup gives a manual tile.

    Four steps, built from the room's name, its hashed channel and its own
    notes.  The same list is shown on the tile's detail pane and in the
    "nothing to automate" card, so the advice cannot drift.
    """
    name = str(channel.get("name") or "this room")
    platform = str(channel.get("platform") or "")
    where = hashtag(channel)
    target = str(channel.get("target_url") or "").strip()
    joined = f" ({target})" if target else ""

    if platform == "meetup":
        return [
            f"Open {name}{joined} and find the organizer's contact.",
            "This group cannot be messaged from the console, so send the copy "
            "from your own mail client.",
            "Paste the copy below, sign your name, and send it yourself.",
            "Come back and record what happened — posted, rejected or skipped.",
        ]
    first = (
        f"Join {name}{joined} and open {where or 'the jobs channel'}."
        if platform == "discord"
        else f"Open {name}{joined} and find where it accepts posts."
    )
    return [
        first,
        "Read the pinned rules first — the room's own notes are below.",
        "Paste the copy, then sign your name.",
        "Come back and press Mark posted once it is live.",
    ]


def mark_error(status: str, reason: str = "", url: str = "") -> str:
    """The validation sentence for a human outcome, or ``""`` when it is fine.

    ``posted`` carries the live URL; ``rejected`` and ``skipped`` carry the
    reason.  A rejection without a reason is not an outcome, it is a shrug.
    """
    status = (status or "").strip()
    if status not in MARK_STATUSES:
        return "Choose posted, rejected or skipped."
    if status == "posted" and not (url or "").strip():
        return "A posted outcome needs the live URL of the post."
    if status in ("rejected", "skipped") and not (reason or "").strip():
        return f"Marking a room {status} needs a reason. It is data, not a failure."
    return ""


def room_kind(channel: Mapping[str, Any]) -> str:
    """The short second half of a tile's description, from the room's record."""
    platform = str(channel.get("platform") or "")
    if platform == "reddit":
        return "weekly pinned thread" if weekly_thread(channel) else "subreddit"
    if platform == "meetup":
        return "messaging disabled" if messaging_disabled(channel) else "organizer DM"
    if platform == "discord":
        text = notes_text(channel).lower()
        if "no invite" in text or "invite link needed" in text or "invite needed" in text:
            return "invite link needed"
        return "no bot in server"
    if platform == "linkedin":
        return "group post"
    return "manual post"


def description(channel: Mapping[str, Any], reason: Optional[str] = None) -> str:
    """``Platform · detail``, or the recorded reason when there is one."""
    platform = str(channel.get("platform") or "")
    detail = (reason or "").strip() or room_kind(channel)
    if len(detail) > 72:
        detail = detail[:71].rstrip() + "…"
    return f"{platform_label(platform)} · {detail}"
