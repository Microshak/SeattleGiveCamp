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
            {"label": "Campaigns", "icon": "✈"},
            {"label": "Websites & listings", "icon": "◎"},
            {"label": "Communities", "icon": "◍"},
            {"label": "Report", "icon": "▥"},
        ],
    },
    {
        "label": "Nonprofits",
        "items": [
            {"label": "Roster", "icon": "◻"},
            {"label": "Campaigns", "icon": "✈"},
            {"label": "Notes", "icon": "✎"},
        ],
    },
    {
        "label": "Money",
        "items": [
            {"label": "Campaigns", "icon": "✈"},
            {"label": "Sponsors", "icon": "◆"},
            {"label": "Grants", "icon": "◈"},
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
            {"label": "Facts", "icon": "⚙"},
            {"label": "Integrations", "icon": "⇄"},
            {"label": "Data & backups", "icon": "▣"},
        ],
    },
]


def nav_groups() -> list[dict[str, Any]]:
    """Return the five sidebar groups, in display order."""
    return NAV_GROUPS


def _macro(template_name: str, macro_name: str) -> Callable[..., Any]:
    """Load a Jinja macro from a partial and expose it as a template global."""
    module = templates.env.get_template(template_name).module
    return getattr(module, macro_name)


templates.env.globals.update(
    nav_groups=nav_groups,
    chip=_macro("partials/chip.html", "chip"),
    stat=_macro("partials/stat.html", "stat"),
)
