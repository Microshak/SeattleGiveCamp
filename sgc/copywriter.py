"""Community copy from ``facts.yaml`` and the room's own rules (PRD 48).

One plain template, constrained by the platform: Reddit's title cap and the
300-character cap some Discords enforce.  The output carries the limit, the
length and a warning whenever a draft had to be trimmed, so the tile can warn
instead of silently cutting a sentence in half.

No model is wired into this build, so :func:`ai_configured` is the honest
answer (``False``) and :func:`compose` always uses the plain template.  The
result shape is what the AI path will return too: the screen does not need to
know which one wrote the draft.  Nothing here sends, posts or writes; it
returns strings.
"""

from __future__ import annotations

import os
from typing import Any, Mapping, Optional

from sgc.communities import (
    messaging_disabled,
    no_links,
    platform_label,
    weekly_thread,
)
from sgc.facts import DATES_PLACEHOLDER, VENUE_PLACEHOLDER, Facts, load_facts

#: The caps a room or a platform actually enforces.  Only the two the PRD
#: names are hard caps; every other platform has no ceiling here, so nothing is
#: invented and nothing is trimmed for a limit that is not real.
LIMITS: dict[str, dict[str, Optional[int]]] = {
    "reddit": {"title": 300, "body": None},
    "discord": {"title": None, "body": 300},
}

DEFAULT_LIMIT: dict[str, Optional[int]] = {"title": None, "body": None}

#: The environment variable a future model client would read.  Setting it does
#: not wire a client in this build; :func:`ai_configured` only reports intent.
AI_ENV = "SGC_LLM_URL"

ELLIPSIS = "…"


def ai_configured(env: Optional[Mapping[str, str]] = None) -> bool:
    """True only when a model endpoint is configured.

    This build has no model client (no dependency, no network call), so the
    screen always gets the plain template.  The function exists so the day a
    client is wired in, no caller changes.
    """
    values = os.environ if env is None else env
    return bool((values.get(AI_ENV) or "").strip())


def _long_date(value: Any) -> str:
    return f"{value.strftime('%B')} {value.day}, {value.year}"


def dates_line(facts: Facts) -> str:
    """The event dates for *facts*, with the same placeholder as the shell."""
    dates = facts.event.dates
    if dates.start is None:
        return DATES_PLACEHOLDER
    if dates.end is None or dates.end == dates.start:
        return _long_date(dates.start)
    if dates.start.year == dates.end.year and dates.start.month == dates.end.month:
        return (
            f"{dates.start.strftime('%B')} {dates.start.day}"
            f"–{dates.end.day}, {dates.end.year}"
        )
    if dates.start.year == dates.end.year:
        return (
            f"{dates.start.strftime('%B')} {dates.start.day} – "
            f"{dates.end.strftime('%B')} {dates.end.day}, {dates.end.year}"
        )
    return f"{_long_date(dates.start)} – {_long_date(dates.end)}"


def venue_text(facts: Facts) -> str:
    """The venue line for *facts*, with the same placeholder as the shell."""
    venue = facts.event.venue
    if venue is None:
        return VENUE_PLACEHOLDER
    parts = [
        venue.name,
        venue.address,
        venue.city,
        f"{venue.state} {venue.zip}".strip(),
    ]
    return ", ".join(part for part in parts if part) or VENUE_PLACEHOLDER


def signup_url(facts: Facts) -> str:
    """Where a reader signs up: the volunteer link, else the event site."""
    return facts.links.volunteer_signup or facts.links.site


def title_line(facts: Facts) -> str:
    """The one title every platform can carry."""
    return (
        f"{facts.event.name} {facts.event.year} — volunteer with a local "
        "nonprofit"
    )


def body_text(channel: Mapping[str, Any], facts: Facts) -> str:
    """The plain template, adapted to the room's written-down rules."""
    paragraphs = [
        f"{facts.event.name} {facts.event.year} is a weekend of building "
        "software with local nonprofits.",
        "Devs, designers and PMs are all welcome — first-timers are the point, "
        "not the exception.",
        f"When: {dates_line(facts)}. Where: {venue_text(facts)}.",
    ]
    signup = signup_url(facts)
    if signup and not no_links(channel):
        paragraphs.append(f"Sign up: {signup}")
    elif signup:
        # The rule came from the channel record, not from a guess.
        paragraphs.append("The sign-up link is in my profile — happy to send it on request.")
    return "\n\n".join(paragraphs)


def limits_for(platform: str) -> dict[str, Optional[int]]:
    return LIMITS.get(platform, DEFAULT_LIMIT)


def fit(text: str, limit: Optional[int]) -> tuple[str, bool]:
    """Trim *text* to *limit* at a sentence or word end; never mid-word.

    Returns ``(text, truncated)``.  A limit of ``None`` means the room has no
    cap, so nothing changes.
    """
    if limit is None or len(text) <= limit:
        return text, False
    cut = text[:limit]
    for separator in (". ", "! ", "? ", "\n"):
        index = cut.rfind(separator)
        if index >= limit // 3:
            return cut[: index + len(separator)].rstrip(), True
    space = cut.rfind(" ")
    if space > 0:
        cut = cut[:space]
    return cut.rstrip() + ELLIPSIS, True


def rules_for(channel: Mapping[str, Any]) -> list[str]:
    """The short rule pills the draft pane shows, in the mockup's shape."""
    rules: list[str] = []
    if weekly_thread(channel):
        rules.append("weekly thread only")
    if no_links(channel):
        rules.append("no links in body")
    limits = limits_for(str(channel.get("platform") or ""))
    if limits.get("title") and not weekly_thread(channel):
        rules.append(f"≤{limits['title']} char title")
    if limits.get("body"):
        rules.append(f"≤{limits['body']} chars")
    if messaging_disabled(channel):
        rules.append("messaging disabled")
    return rules


def _warn(
    platform: str,
    title_cut: bool,
    body_cut: bool,
    raw_title: str,
    raw_body: str,
) -> str:
    limits = limits_for(platform)
    label = platform_label(platform)
    parts: list[str] = []
    if title_cut:
        parts.append(
            f"the title was trimmed to {limits['title']} characters for {label} "
            f"(was {len(raw_title)})"
        )
    if body_cut:
        parts.append(
            f"the copy was trimmed to {limits['body']} characters for {label} "
            f"(was {len(raw_body)})"
        )
    if not parts:
        return ""
    return "This room has a cap; " + ", ".join(parts) + "."


def compose(
    channel: Mapping[str, Any], facts: Optional[Facts] = None
) -> dict[str, Any]:
    """Compose one room's copy, fitted to that platform's limits.

    Returns the title, the body (also as ``text`` for a single paste box), the
    rules read from the room, the limit and length, and a ``warning`` whenever
    something was trimmed.
    """
    source = facts if facts is not None else load_facts()
    platform = str(channel.get("platform") or "other")
    limits = limits_for(platform)
    raw_title = title_line(source)
    raw_body = body_text(channel, source)
    title, title_cut = fit(raw_title, limits.get("title"))
    body, body_cut = fit(raw_body, limits.get("body"))
    return {
        "channel_id": str(channel.get("channel_id") or ""),
        "name": str(channel.get("name") or ""),
        "platform": platform,
        "title": title,
        "body": body,
        "text": body,
        "rules": rules_for(channel),
        "length": len(body),
        "title_length": len(title),
        "limit": limits.get("body"),
        "title_limit": limits.get("title"),
        "truncated": title_cut or body_cut,
        "warning": _warn(platform, title_cut, body_cut, raw_title, raw_body),
        "source": "facts.yaml · plain template",
        "ai": False,
    }


def channel_copy(
    channel: Mapping[str, Any], facts: Optional[Facts] = None
) -> dict[str, Any]:
    """The effective copy: the channel's own saved text, else composed text.

    A saved copy is never cut — it was written for this room and is what the
    driver must paste.  If it is over the platform cap, the view says so
    instead of quietly changing it.
    """
    copy = channel.get("copy") or {}
    text = str(copy.get("text") or "").strip()
    if not text:
        return compose(channel, facts)
    source = facts if facts is not None else load_facts()
    limits = limits_for(str(channel.get("platform") or "other"))
    limit = limits.get("body")
    over = limit is not None and len(text) > limit
    warning = str(copy.get("warning") or "").strip()
    if over:
        warning = (
            f"The saved copy is {len(text)} characters; this platform caps it at "
            f"{limit}. It is used as-is — regenerate to fit."
        )
    return {
        "channel_id": str(channel.get("channel_id") or ""),
        "name": str(channel.get("name") or ""),
        "platform": str(channel.get("platform") or "other"),
        "title": str(copy.get("title") or "").strip() or title_line(source),
        "body": text,
        "text": text,
        "rules": rules_for(channel),
        "length": len(text),
        "title_length": len(str(copy.get("title") or title_line(source))),
        "limit": limit,
        "title_limit": limits.get("title"),
        "truncated": False,
        "warning": warning,
        "source": "channel copy",
        "ai": False,
    }
