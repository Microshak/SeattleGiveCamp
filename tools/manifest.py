"""Authoritative sheet → collection manifest (PRD 25 §7).

Plain dataclasses, not YAML: no new dependency and the ids are validated at
import time so a missing spreadsheet fails loudly instead of importing nothing.

``TABS`` lists every tab in the seven spreadsheets exactly once, including the
dead tabs, with an explicit ``skip`` reason when it is intentionally not
imported.
"""

from __future__ import annotations

from dataclasses import dataclass

SPREADSHEETS: dict[str, str] = {
    "charities": "1R9abQ2pbaiypiI3tnsqcdT05F4kk9p79hmaVC9meRGA",
    "sponsors": "1B4YouiAPKy_kRUdYcjxtpPk7zKpdURdoSncXSNjIFc0",
    "alumni": "14ydq_hhb1zivbkfWn4koSA5CwGlLpPmKNsqB51ITk8A",
    "volunteers": "1N-O4aNEIrv2louiTeEOaSEkGiKGOcxezONqDzLBdU3c",
    "channels": "1z0Xck2Ux51zLFzfAj7BAtKVYVAX_s67lCXKeIl9p5Hk",
    "groups": "15VaS7JSNN8p8eOI98eBPShnQHVWA4cB4lc-xuX1ZiO4",
    "colleges": "16zH7bcmosd1dCum3_kiojb4ovOfr9NjcBfmNsDH7-dk",
}

#: Alias used by the PRD text.
SHEETS = SPREADSHEETS


@dataclass(frozen=True)
class TabSpec:
    sheet: str
    tab: str
    entity: str
    kind: str | None = None
    campaign_slug: str | None = None
    header_mode: str = "present"  # present | absent | any
    required_headers: tuple[str, ...] = ()
    skip: str | None = None

    @property
    def key(self) -> str:
        return f"{self.sheet}/{self.tab}"

    @property
    def sheet_id(self) -> str:
        return SPREADSHEETS[self.sheet]

    @property
    def is_importable(self) -> bool:
        return self.skip is None


TABS: tuple[TabSpec, ...] = (
    # ── Filtered Charities ────────────────────────────────────────────────
    TabSpec(
        "charities",
        "Filtered Charities",
        "organizations",
        kind="nonprofit",
        required_headers=("CharityId", "Name", "Email"),
    ),
    TabSpec(
        "charities",
        "Outreach Tracking",
        "outreach",
        campaign_slug="nonprofits-2026",
        required_headers=("Charity", "Assignee", "Notes"),
    ),
    TabSpec(
        "charities",
        "Consulting Companies",
        "organizations",
        kind="consulting_firm",
        required_headers=("name",),
    ),
    TabSpec(
        "charities",
        "Consulting Tracking",
        "outreach",
        campaign_slug="consulting-2026",
        skip="empty: created by GMailer, never used (0 data rows)",
    ),
    TabSpec(
        "charities",
        "Venue Sources",
        "organizations",
        kind="venue",
        required_headers=("name",),
    ),
    TabSpec(
        "charities",
        "Venues",
        "organizations",
        kind="venue",
        required_headers=("name",),
    ),
    TabSpec(
        "charities",
        "Venue Tracking",
        "outreach",
        campaign_slug="venue-2026",
        skip="empty: never used (venue program closed)",
    ),
    # ── Sponsors ──────────────────────────────────────────────────────────
    TabSpec(
        "sponsors",
        "Nonprofits",
        "organizations",
        kind="sponsor_prospect",
        required_headers=("Name", "Email"),
    ),
    TabSpec(
        "sponsors",
        "Companies",
        "organizations",
        kind="sponsor_prospect",
        header_mode="absent",
    ),
    TabSpec(
        "sponsors",
        "Tracking",
        "outreach",
        campaign_slug="sponsors-2026",
    ),
    TabSpec(
        "sponsors",
        "Forms",
        "forms",
        campaign_slug="sponsor-forms-2026",
        required_headers=("Company", "URL"),
    ),
    # ── Alumn ─────────────────────────────────────────────────────────────
    TabSpec(
        "alumni",
        "Alumn",
        "people",
        kind="alumni",
        required_headers=("Name", "Email"),
    ),
    TabSpec(
        "alumni",
        "Tracking",
        "outreach",
        campaign_slug="alumni-2026",
    ),
    # ── Volunteer ─────────────────────────────────────────────────────────
    TabSpec(
        "volunteers",
        "Volunteer",
        "people",
        kind="volunteer",
        required_headers=("Name", "Email"),
    ),
    TabSpec(
        "volunteers",
        "Tracking",
        "outreach",
        campaign_slug="volunteer-2026",
        header_mode="absent",
        skip="headerless-empty: the double-send trap; expected to have 0 rows",
    ),
    TabSpec(
        "volunteers",
        "Alum",
        "people",
        kind="alumni",
        required_headers=("Name", "Email"),
    ),
    # ── Volunteer Channel ─────────────────────────────────────────────────
    TabSpec(
        "channels",
        "Volunteer Channels",
        "channels",
        campaign_slug="volunteer-channels-2026",
    ),
    TabSpec(
        "channels",
        "University Career Centers",
        "organizations",
        kind="college",
        campaign_slug="university-2026",
    ),
    TabSpec(
        "channels",
        "University Tracking",
        "outreach",
        campaign_slug="university-2026",
    ),
    TabSpec(
        "channels",
        "Sheet1",
        "outreach",
        skip="empty: dead tab (0 rows, no header)",
    ),
    # ── Student Groups ────────────────────────────────────────────────────
    TabSpec(
        "groups",
        "Group",
        "organizations",
        kind="student_group",
        campaign_slug="student-groups-2026",
    ),
    TabSpec(
        "groups",
        "Tracking",
        "outreach",
        campaign_slug="student-groups-2026",
    ),
    # ── Colleges ──────────────────────────────────────────────────────────
    TabSpec(
        "colleges",
        "College",
        "organizations",
        kind="college",
        campaign_slug="college-2026",
    ),
    TabSpec(
        "colleges",
        "Tracking",
        "outreach",
        campaign_slug="college-2026",
    ),
)

TAB_BY_KEY: dict[str, TabSpec] = {spec.key: spec for spec in TABS}

if len(TAB_BY_KEY) != len(TABS):
    raise RuntimeError("duplicate tab in manifest")

for _key, _value in SPREADSHEETS.items():
    if not _value:
        raise RuntimeError(f"spreadsheet id for {_key!r} is empty")
    if len(_value) != 44:
        raise RuntimeError(f"spreadsheet id for {_key!r} is not 44 characters")


def for_sheet(sheet: str) -> list[TabSpec]:
    return [spec for spec in TABS if spec.sheet == sheet]


def importable() -> list[TabSpec]:
    return [spec for spec in TABS if spec.is_importable]


def skipped() -> list[TabSpec]:
    return [spec for spec in TABS if not spec.is_importable]
