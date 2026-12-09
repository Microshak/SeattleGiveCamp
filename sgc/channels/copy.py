"""Listing copy from ``facts.yaml`` (PRD 47).

A channel that already holds copy keeps it: those rows are what the volunteer
campaign generated from the same facts.  A channel with no copy gets a short,
factual listing built from the event's facts, with the honest placeholders for
anything that is not set yet.  No date, venue or link is typed here.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional

from sgc.facts import Facts, event_dates, load_facts, venue_line


def listing_title(facts: Facts) -> str:
    """The listing's title, built only from the event's name and year."""
    return (
        f"{facts.event.name} {facts.event.year} — volunteer with a local "
        "nonprofit team"
    )


def listing_body(facts: Facts) -> str:
    """A short factual blurb; unknown dates/venue show their placeholders."""
    lines = [
        f"{facts.event.name} brings volunteers and local nonprofits together "
        "to build software.",
        f"When: {event_dates()}. Where: {venue_line()}.",
    ]
    signup = facts.links.volunteer_signup or facts.links.site
    if signup:
        lines.append(f"Sign up: {signup}")
    if facts.links.site and facts.links.site != signup:
        lines.append(f"More: {facts.links.site}")
    return "\n\n".join(lines)


def listing_url(facts: Facts) -> str:
    """Where a reader signs up: the volunteer link, else the event site."""
    return facts.links.volunteer_signup or facts.links.site


def channel_copy(
    channel: Mapping[str, Any], facts: Optional[Facts] = None
) -> dict[str, Any]:
    """The copy for one channel, its own text first and generated text second."""
    source = facts if facts is not None else load_facts()
    copy = channel.get("copy") or {}
    text = str(copy.get("text") or "").strip()
    if text:
        return {
            "channel_id": str(channel.get("channel_id") or ""),
            "name": str(channel.get("name") or ""),
            # The stored text was written for its own season; do not hang the
            # current event year on it.  Use the copy's title when it has one.
            "title": str(copy.get("title") or "").strip()
            or f"{source.event.name} volunteer listing",
            "body": text,
            "url": listing_url(source),
            "source": "channel copy (volunteer campaign)",
        }
    return {
        "channel_id": str(channel.get("channel_id") or ""),
        "name": str(channel.get("name") or ""),
        "title": listing_title(source),
        "body": listing_body(source),
        "url": listing_url(source),
        "source": "facts.yaml",
    }
