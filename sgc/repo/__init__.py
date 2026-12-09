"""Public repository API.

Importing this package does not open a connection; each function obtains the
database lazily through :mod:`sgc.db`.
"""

from __future__ import annotations

from sgc.repo import (
    campaigns,
    channels,
    forms,
    organizations,
    outreach,
    people,
    runs,
    settings,
    sponsors,
    suppressions,
)

__all__ = [
    "campaigns",
    "channels",
    "forms",
    "organizations",
    "outreach",
    "people",
    "runs",
    "settings",
    "sponsors",
    "suppressions",
]
