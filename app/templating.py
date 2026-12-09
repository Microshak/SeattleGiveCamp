"""One Jinja environment for every screen.

The sidebar is data, not repeated markup: :func:`nav_groups` returns the five
groups in fixed order and marks the screens that do not exist yet.  ``chip`` and
``stat`` are Jinja macros, registered as globals so templates render the design
source markup in one place.
"""

from __future__ import annotations

from typing import Any, Callable

from fastapi.templating import Jinja2Templates

from app.settings import Settings
from app.sponsor_stores import last_owed
from sgc.facts import (
    donate_url,
    ein,
    event_dates,
    event_year,
    unsubscribe_line,
    venue_line,
)
from sgc.integrations import last_broken_count

_settings = Settings()

templates = Jinja2Templates(directory=str(_settings.templates_dir))

#: Sidebar groups, in the order the design fixes.  An item without ``href`` is
#: not built yet and renders as ``<span class="nav-item soon">``.
NAV_GROUPS: list[dict[str, Any]] = [
    {
        "label": "Volunteers",
        "items": [
            {
                "label": "Roster",
                "icon": "☰",
                "key": "volunteers.roster",
                "href": "/volunteers",
            },
            {
                "label": "Campaigns",
                "icon": "✈",
                "key": "volunteers.campaigns",
                "href": "/volunteers/campaigns",
            },
            {"label": "Websites & listings", "icon": "◎", "key": "volunteers.listings", "href": "/volunteers/listings"},
            {
                "label": "Communities",
                "icon": "◍",
                "key": "volunteers.communities",
                "href": "/volunteers/communities",
            },
            {
                "label": "Report",
                "icon": "▥",
                "key": "volunteers.report",
                "href": "/volunteers/report",
            },
        ],
    },
    {
        "label": "Nonprofits",
        "items": [
            {
                "label": "Roster",
                "icon": "◻",
                "key": "nonprofits.roster",
                "href": "/nonprofits",
            },
            {"label": "Campaigns", "icon": "✈"},
            {
                "label": "Notes",
                "icon": "✎",
                "key": "nonprofits.notes",
                "href": "/nonprofits/notes",
            },
        ],
    },
    {
        "label": "Money",
        "items": [
            {"label": "Campaigns", "icon": "✈"},
            {
                "label": "Sponsors",
                "icon": "◆",
                "key": "money.sponsors",
                "href": "/money/sponsors",
            },
            {
                "label": "Grants",
                "icon": "◈",
                "key": "money.grants",
                "href": "/money/grants",
            },
        ],
    },
    {
        "label": "Event",
        "items": [
            {"label": "Venues", "icon": "⌖"},
        ],
    },
    {
        "label": "Settings",
        "items": [
            {
                "label": "Facts",
                "icon": "⚙",
                "key": "settings.facts",
                "href": "/settings/facts",
            },
            {
                "label": "Integrations",
                "icon": "⇄",
                "key": "settings.integrations",
                "href": "/settings/integrations",
            },
            {
                "label": "Data & backups",
                "icon": "▣",
                "key": "settings.data",
                "href": "/settings/data",
            },
        ],
    },
]


def nav_groups() -> list[dict[str, Any]]:
    """Return the five sidebar groups, in display order.

    The Integrations badge is the broken count from the last check pass.  It
    stays absent until a pass has run, so a fresh process never shows an
    invented number.  The Sponsors badge is the owed-benefit count from the last
    board load; it too is absent until the board has computed one.
    """
    broken = last_broken_count()
    owed = last_owed()
    groups: list[dict[str, Any]] = []
    for group in NAV_GROUPS:
        items: list[dict[str, Any]] = []
        for item in group["items"]:
            entry = dict(item)
            if broken is not None and entry.get("key") == "settings.integrations":
                entry["badge"] = broken
            if owed is not None and entry.get("key") == "money.sponsors":
                entry["badge"] = owed
                entry["badge_tone"] = "warn" if owed else ""
            items.append(entry)
        groups.append({"label": group["label"], "items": items})
    return groups


def _macro(template_name: str, macro_name: str) -> Callable[..., Any]:
    """Load a Jinja macro from a partial and expose it as a template global."""
    module = templates.env.get_template(template_name).module
    return getattr(module, macro_name)


class _Renderer:
    """A zero-argument facts renderer that works with and without ``()``.

    The design writes ``{{ venue_line }}``; Jinja prints a bare function object
    rather than calling it, so the global is an object whose ``__str__`` renders
    the current facts.  ``{{ venue_line() }}`` also returns the string.
    """

    def __init__(self, renderer: Callable[[], str]) -> None:
        self._renderer = renderer

    def __call__(self) -> str:
        return self._renderer()

    def __str__(self) -> str:
        return self._renderer()

    def __bool__(self) -> bool:
        return bool(self._renderer())


templates.env.globals.update(
    nav_groups=nav_groups,
    chip=_macro("partials/chip.html", "chip"),
    stat=_macro("partials/stat.html", "stat"),
    venue_line=_Renderer(venue_line),
    event_dates=_Renderer(event_dates),
    event_year=_Renderer(event_year),
    donate_url=_Renderer(donate_url),
    unsubscribe_line=_Renderer(unsubscribe_line),
    ein=_Renderer(ein),
)
