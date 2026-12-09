"""Shared pytest fixtures.

Repository tests use a live Atlas connection against ``sgc_test`` and are
skipped (not failed) when credentials are unavailable.  They never touch the
production ``sgc`` database.
"""

from __future__ import annotations

import csv
import json
import os
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

import pytest

from app.campaign_stores import (
    SENT_STATUSES,
    STATE_TONES,
    AudienceError,
    first_recipient,
    interval_label,
    window_label,
)
from app.rosters import changed_fields
from sgc import pipeline
from sgc import template_checks, templates_store
from sgc.audience import audience_summary
from sgc.config import load_settings
from sgc.db import get_db, ping, reset_client
from sgc.normalize import slugify
from sgc.repo.campaigns import CampaignError
from sgc.schema import apply, drop_all

#: The only hosts the destructive repository fixtures may touch.  Anything else
#: — notably the production Atlas cluster in the repo `.env` — is skipped unless
#: the operator explicitly opts in, so a plain ``pytest -q`` can never create or
#: drop collections there.
LOCAL_DB_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
REMOTE_OPT_IN = "SGC_TEST_DB_REMOTE"
TEST_DB_NAME = "sgc_test"
PRODUCTION_DB_NAME = "sgc"


def remote_tests_opted_in() -> bool:
    """True only for the explicit ``SGC_TEST_DB_REMOTE=1`` opt-in."""
    return os.environ.get(REMOTE_OPT_IN, "").strip() == "1"


def live_database_decision(
    host: str, opt_in: bool, configured_db: str
) -> str:
    """Decide what to do with the destructive live-database fixtures.

    ``"run"`` for localhost always; for a remote host only with the explicit
    opt-in, and never when ``SGC_DB_NAME`` already names production.
    """
    clean_host = (host or "").lower()
    clean_db = (configured_db or "").strip()
    if clean_host in LOCAL_DB_HOSTS:
        return "run"
    if not opt_in:
        return "skip"
    if clean_db == PRODUCTION_DB_NAME:
        return "refuse"
    return "run"


def safe_test_database(name: str) -> bool:
    """The only database the destructive fixtures may drop and recreate."""
    return name == TEST_DB_NAME


@pytest.fixture(scope="session")
def live_available():
    reset_client()
    settings = load_settings()
    host = (urlsplit(settings.mongodb_uri).hostname or "").lower()
    decision = live_database_decision(
        host, remote_tests_opted_in(), os.environ.get("SGC_DB_NAME", "")
    )
    if decision == "skip":
        pytest.skip(
            "live database tests are disabled against a remote cluster; "
            f"set {REMOTE_OPT_IN}=1 to opt in (only {TEST_DB_NAME!r} is ever dropped)"
        )
    if decision == "refuse":
        pytest.fail(
            "refusing to run the destructive live-database fixtures against "
            f"{PRODUCTION_DB_NAME!r}; {REMOTE_OPT_IN}=1 only runs with "
            f"{TEST_DB_NAME!r} as the resolved test database"
        )
    result = ping()
    if not result["ok"]:
        pytest.skip(f"MongoDB unavailable: {result['error']}")
    return True


@pytest.fixture()
def test_db(monkeypatch, live_available):
    monkeypatch.setenv("SGC_DB_NAME", TEST_DB_NAME)
    reset_client()
    db = get_db()
    if not safe_test_database(db.name):
        pytest.fail(
            "refusing to drop/apply against "
            f"{db.name!r}; the destructive fixtures only run against "
            f"{TEST_DB_NAME!r}"
        )
    drop_all(db)
    apply(db, validators=True, strict=False)
    try:
        yield db
    finally:
        drop_all(db)
        reset_client()


# ---------------------------------------------------------------------------
# Offline roster stores for PRD 42
#
# The real stores live in ``app.roster_stores``.  These fakes implement the
# same method surface against the fixture CSVs, so route, import and delete
# tests never open a connection.
# ---------------------------------------------------------------------------

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _load_rows(name: str) -> list[dict[str, str]]:
    with (FIXTURES / name).open(newline="") as handle:
        return list(csv.DictReader(handle))


def _people_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index, raw in enumerate(_load_rows("roster_people.csv"), start=1):
        year = raw.get("first_year", "").strip()
        stage = raw.get("stage", "").strip()
        rows.append(
            {
                "id": f"p{index:04d}",
                "name": raw["name"],
                "email": raw.get("email", ""),
                "first_year": int(year) if year.isdigit() else "",
                "stage": stage,
                "roles": [stage] if stage else [],
            }
        )
    return rows


def _org_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index, raw in enumerate(
        _load_rows("roster_organizations.csv"), start=1
    ):
        rows.append(
            {
                "id": f"o{index:04d}",
                "name": raw["name"],
                "city": raw.get("city", ""),
                "state": raw.get("state", ""),
                "email": raw.get("email", ""),
                "irs_status": raw.get("irs_status", ""),
                "stage": "",
            }
        )
    return rows


def _slice(rows: list[dict[str, Any]], page: int, per_page: int) -> list[dict[str, Any]]:
    start = max(0, page - 1) * per_page
    return [dict(row) for row in rows[start : start + per_page]]


class FakePeopleStore:
    def __init__(
        self,
        rows: Optional[list[dict[str, Any]]] = None,
        sends: Optional[dict[str, list[dict[str, str]]]] = None,
        campaigns: Optional[list[dict[str, Any]]] = None,
    ) -> None:
        self.rows = [dict(row) for row in (rows if rows is not None else _people_rows())]
        self.sends = sends or {}
        self.campaigns = campaigns or [
            {"slug": "alumni-2026", "name": "Alumni outreach 2026", "year": 2026}
        ]
        self.writes: list[str] = []

    def stats(self) -> dict[str, int]:
        return {
            "total": len(self.rows),
            "volunteers": sum(1 for row in self.rows if "volunteer" in row["roles"]),
            "alumni": sum(1 for row in self.rows if "alumni" in row["roles"]),
            "missing_email": sum(1 for row in self.rows if not row["email"]),
        }

    def years(self) -> list[int]:
        return sorted(
            {row["first_year"] for row in self.rows if row["first_year"]}
        )

    def list(
        self,
        *,
        q: str = "",
        stage: str = "",
        year: Optional[int] = None,
        missing_email: bool = False,
        ticket: Optional[list[str]] = None,
        ticket_present: bool = False,
        sort: str = "name",
        direction: str = "asc",
        page: int = 1,
        per_page: int = 100,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = list(self.rows)
        if q:
            needle = q.lower()
            rows = [
                row
                for row in rows
                if needle in row["name"].lower() or needle in row["email"].lower()
            ]
        if stage:
            rows = [row for row in rows if stage in row["roles"]]
        if year:
            rows = [row for row in rows if row["first_year"] == int(year)]
        if missing_email:
            rows = [row for row in rows if not row["email"]]
        if ticket:
            wanted = {value.lower() for value in ticket}
            rows = [
                row for row in rows if str(row.get("ticket") or "").lower() in wanted
            ]
        elif ticket_present:
            rows = [row for row in rows if row.get("ticket")]
        keys = {
            "name": lambda row: row["name"].lower(),
            "email": lambda row: row["email"].lower(),
            "first_year": lambda row: (row["first_year"] == "", row["first_year"]),
            "stage": lambda row: (row["stage"] or "").lower(),
        }
        key = keys.get(sort, keys["name"])
        rows.sort(key=key, reverse=direction == "desc")
        return _slice(rows, page, per_page), len(rows)

    def get(self, person_id: str) -> Optional[dict[str, Any]]:
        for row in self.rows:
            if row["id"] == person_id:
                return dict(row)
        return None

    def update(
        self, person_id: str, field_name: str, value: Any
    ) -> Optional[dict[str, Any]]:
        for row in self.rows:
            if row["id"] != person_id:
                continue
            if field_name == "stage":
                row["stage"] = value
                row["roles"] = [value]
            else:
                row[field_name] = value
            self.writes.append(f"update {field_name}")
            return dict(row)
        return None

    def add(
        self,
        *,
        name: str,
        email: str,
        first_year: Optional[int] = None,
        stage: str = "",
    ) -> dict[str, Any]:
        row = {
            "id": f"p{len(self.rows) + 1:04d}",
            "name": name,
            "email": email,
            "first_year": first_year or "",
            "stage": stage,
            "roles": [stage] if stage else [],
        }
        self.rows.append(row)
        self.writes.append("add")
        return dict(row)

    def delete(self, person_id: str) -> bool:
        for index, row in enumerate(self.rows):
            if row["id"] == person_id:
                del self.rows[index]
                self.writes.append("delete")
                return True
        return False

    def references(self, person_id: str) -> dict[str, Any]:
        sends = list(self.sends.get(person_id, []))
        return {
            "campaigns": list(self.campaigns),
            "sends": [dict(send) for send in sends],
            "send_count": len(sends),
            "shown": len(sends),
        }

    def find_for_import(
        self, *, name: str = "", email: str = ""
    ) -> Optional[dict[str, Any]]:
        normalized = (email or "").lower()
        if normalized:
            for row in self.rows:
                if row["email"].lower() == normalized:
                    return dict(row)
        if name:
            for row in self.rows:
                if row["name"].lower() == name.lower():
                    return dict(row)
        return None

    def apply_import(self, record: dict[str, Any]) -> str:
        existing = self.find_for_import(
            name=record.get("name", ""), email=record.get("email", "")
        )
        if existing is None:
            self.add(
                name=record["name"],
                email=record.get("email") or "",
                first_year=record.get("first_year"),
                stage=record.get("stage") or "",
            )
            return "new"
        changes = changed_fields("volunteer", existing, record)
        if not changes:
            return "duplicate"
        for row in self.rows:
            if row["id"] != existing["id"]:
                continue
            for field_name in changes:
                if field_name == "stage":
                    if record["stage"] not in row["roles"]:
                        row["roles"].append(record["stage"])
                    row["stage"] = row["roles"][0]
                else:
                    row[field_name] = record.get(field_name)
        self.writes.append("import update")
        return "updated"


class FakeOrganizationsStore:
    def __init__(
        self,
        rows: Optional[list[dict[str, Any]]] = None,
        contacted: Optional[set[str]] = None,
        sends: Optional[dict[str, list[dict[str, str]]]] = None,
    ) -> None:
        self.rows = [dict(row) for row in (rows if rows is not None else _org_rows())]
        self.sends = sends or {}
        default = {
            row["email"]
            for row in self.rows[:40]
            if row["email"]
        }
        self.contacted = set(contacted) if contacted is not None else default
        self.campaigns = [
            {
                "slug": "nonprofits-2026",
                "name": "Nonprofit outreach 2026",
                "year": 2026,
            }
        ]
        self.writes: list[str] = []

    def contacted_emails(self) -> set[str]:
        return set(self.contacted)

    def stats(self) -> dict[str, Any]:
        contacted = sum(1 for row in self.rows if row["email"] in self.contacted)
        return {
            "total": len(self.rows),
            "wa": sum(1 for row in self.rows if row["state"] == "WA"),
            "or": sum(1 for row in self.rows if row["state"] == "OR"),
            "contacted": contacted,
            "not_contacted": len(self.rows) - contacted,
            "sends": len(self.contacted),
            "irs": {
                status: sum(1 for row in self.rows if row["irs_status"] == status)
                for status in ("Active", "Delinquent", "Merged")
            },
        }

    def list(
        self,
        *,
        q: str = "",
        state: str = "",
        irs_status: str = "",
        stage: str = "",
        contacted: Optional[bool] = None,
        sort: str = "name",
        direction: str = "asc",
        page: int = 1,
        per_page: int = 100,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = list(self.rows)
        if q:
            needle = q.lower()
            rows = [
                row
                for row in rows
                if needle in row["name"].lower()
                or needle in row["email"].lower()
                or needle in row["city"].lower()
            ]
        if state:
            rows = [row for row in rows if row["state"] == state.upper()]
        if irs_status:
            rows = [row for row in rows if row["irs_status"] == irs_status]
        if stage:
            rows = [row for row in rows if row["stage"] == stage]
        if contacted is True:
            rows = [row for row in rows if row["email"] in self.contacted]
        elif contacted is False:
            rows = [row for row in rows if row["email"] not in self.contacted]
        keys = {
            "name": lambda row: row["name"].lower(),
            "city": lambda row: row["city"].lower(),
            "email": lambda row: row["email"].lower(),
            "irs": lambda row: row["irs_status"],
            "stage": lambda row: row["stage"],
        }
        key = keys.get(sort, keys["name"])
        rows.sort(key=key, reverse=direction == "desc")
        return _slice(rows, page, per_page), len(rows)

    def get(self, org_id: str) -> Optional[dict[str, Any]]:
        for row in self.rows:
            if row["id"] == org_id:
                return dict(row)
        return None

    def update(
        self, org_id: str, field_name: str, value: Any
    ) -> Optional[dict[str, Any]]:
        for row in self.rows:
            if row["id"] != org_id:
                continue
            row[field_name] = value
            if field_name == "email":
                row["email"] = value
            self.writes.append(f"update {field_name}")
            return dict(row)
        return None

    def add(
        self,
        *,
        name: str,
        city: str = "",
        email: str = "",
        irs_status: str = "",
    ) -> dict[str, Any]:
        row = {
            "id": f"o{len(self.rows) + 1:04d}",
            "name": name,
            "city": city,
            "state": "",
            "email": email,
            "irs_status": irs_status,
            "stage": "",
        }
        self.rows.append(row)
        self.writes.append("add")
        return dict(row)

    def delete(self, org_id: str) -> bool:
        for index, row in enumerate(self.rows):
            if row["id"] == org_id:
                del self.rows[index]
                self.writes.append("delete")
                return True
        return False

    def references(self, org_id: str) -> dict[str, Any]:
        sends = list(self.sends.get(org_id, []))
        return {
            "campaigns": list(self.campaigns),
            "sends": [dict(send) for send in sends],
            "send_count": len(sends),
            "shown": len(sends),
        }

    def find_for_import(
        self, *, name: str = "", email: str = ""
    ) -> Optional[dict[str, Any]]:
        normalized = (email or "").lower()
        if normalized:
            for row in self.rows:
                if row["email"].lower() == normalized:
                    return dict(row)
        if name:
            for row in self.rows:
                if row["name"].lower() == name.lower():
                    return dict(row)
        return None

    def apply_import(self, record: dict[str, Any]) -> str:
        existing = self.find_for_import(
            name=record.get("name", ""), email=record.get("email", "")
        )
        if existing is None:
            self.add(
                name=record["name"],
                city=record.get("city") or "",
                email=record.get("email") or "",
                irs_status=record.get("irs_status") or "",
            )
            return "new"
        changes = changed_fields("nonprofit", existing, record)
        if not changes:
            return "duplicate"
        for row in self.rows:
            if row["id"] == existing["id"]:
                for field_name in changes:
                    row[field_name] = record.get(field_name)
        self.writes.append("import update")
        return "updated"


class FakeNotesStore:
    def __init__(self, content: str = "") -> None:
        self.content = content
        self.saved: list[str] = []

    def get(self) -> str:
        return self.content

    def save(self, value: str) -> None:
        self.content = value
        self.saved.append(value)

    def sources(self) -> dict[str, int]:
        return {"organizations": 250, "sends": 40, "forms": 13}


@pytest.fixture()
def people_store() -> FakePeopleStore:
    return FakePeopleStore()


@pytest.fixture()
def organizations_store() -> FakeOrganizationsStore:
    return FakeOrganizationsStore()


@pytest.fixture()
def notes_store() -> FakeNotesStore:
    return FakeNotesStore()


@pytest.fixture()
def empty_people_store() -> FakePeopleStore:
    return FakePeopleStore([])


@pytest.fixture()
def empty_organizations_store() -> FakeOrganizationsStore:
    return FakeOrganizationsStore([], contacted=set())


@pytest.fixture()
def empty_notes_store() -> FakeNotesStore:
    return FakeNotesStore()


# ---------------------------------------------------------------------------
# Offline campaign store for PRD 43
#
# The real store lives in ``app.campaign_stores``.  This fake implements the
# same method surface against ``tests/fixtures/campaigns.json``, so the list,
# detail, rename and delete routes never open a connection.
# ---------------------------------------------------------------------------

CAMPAIGN_FIXTURES = FIXTURES / "campaigns.json"


def _campaign_fixture() -> dict[str, Any]:
    with CAMPAIGN_FIXTURES.open() as handle:
        return json.load(handle)


class FakeCampaignStore:
    SECTION_KIND = "volunteer_recruitment"

    def __init__(
        self,
        rows: Optional[list[dict[str, Any]]] = None,
        sends: Optional[dict[str, list[str]]] = None,
    ) -> None:
        data = _campaign_fixture()
        self.rows = [
            dict(row) for row in (rows if rows is not None else data["campaigns"])
        ]
        self.sends = {
            slug: list(states)
            for slug, states in (
                sends if sends is not None else data["sends"]
            ).items()
        }
        #: Optional canned audience rows for the template-preview tests.
        self.audience_rows: list[dict[str, Any]] = []
        #: Optional override for the Delivery estimate's "will send" count.
        self.will_send_override: Optional[int] = None
        self.writes: list[str] = []

    # -- view models ------------------------------------------------------

    def _card(self, row: dict[str, Any]) -> dict[str, Any]:
        slug = str(row.get("slug") or "")
        status = str(row.get("status") or "draft")
        list_id = str(row.get("list_id") or "")
        template_id = str(row.get("template_id") or "")
        people = int(row.get("people") or 0)
        states = self.sends.get(slug, [])
        sent = sum(1 for state in states if state in SENT_STATUSES)
        queued = states.count("queued")
        return {
            "slug": slug,
            "name": str(row.get("name") or slug),
            "kind": str(row.get("kind") or ""),
            "status": status,
            "state_label": status,
            "state_tone": STATE_TONES.get(status, "new"),
            "year": row.get("year"),
            "list": {
                "id": list_id,
                "name": str(row.get("list_name") or list_id),
                "people": people,
                "has": bool(list_id),
            },
            "template": {
                "id": template_id,
                "name": str(row.get("template_name") or template_id),
                "recipients": people,
                "has": bool(template_id),
            },
            "sends": len(states),
            "sent": sent,
            "queued": queued,
            "percent": min(100, round(sent * 100 / people)) if people else 0,
            "interval_label": interval_label(row.get("delivery")),
            "window_label": window_label(row.get("delivery")),
        }

    def list(self, kind: Optional[str] = None) -> list[dict[str, Any]]:
        wanted = kind or self.SECTION_KIND
        return [self._card(row) for row in self.rows if row.get("kind") == wanted]

    def stats(self, rows: list[dict[str, Any]]) -> dict[str, int]:
        return {
            "campaigns": len(rows),
            "queued": sum(row["queued"] for row in rows),
            "sent": sum(row["sent"] for row in rows),
        }

    def _row(self, slug: str) -> dict[str, Any]:
        for row in self.rows:
            if row.get("slug") == slug:
                return row
        raise CampaignError("not_found", f"No campaign has the slug {slug!r}.")

    def get(self, slug: str) -> dict[str, Any]:
        row = self._row(slug)
        card = self._card(row)
        delivery = row.get("delivery") or {}
        card["delivery"] = delivery
        start_at = delivery.get("start_at")
        card["start_label"] = (
            start_at.strftime("%d %b %Y")
            if start_at is not None and hasattr(start_at, "strftime")
            else "not scheduled"
        )
        card["audience"] = row.get("audience") or {}
        card["email_defaults"] = row.get("email_defaults") or {}
        card["goal_amount"] = row.get("goal_amount")
        card["sender"] = row.get("sender") or {}
        card["members"] = row.get("members") or []
        card["state"] = pipeline.current_state(row)
        card["state_label"] = pipeline.STATE_LABELS.get(card["state"], card["state"])
        card["state_tone"] = pipeline.STATE_TONES.get(card["state"], "new")
        return card

    def references(self, slug: str) -> dict[str, Any]:
        row = self._row(slug)
        list_id = str(row.get("list_id") or "")
        template_id = str(row.get("template_id") or "")
        return {
            "campaign": row,
            "sends": len(self.sends.get(slug, [])),
            "list": {
                "id": list_id,
                "name": str(row.get("list_name") or list_id),
                "people": int(row.get("people") or 0),
                "has": bool(list_id),
            },
            "template": {
                "id": template_id,
                "name": str(row.get("template_name") or template_id),
                "has": bool(template_id),
            },
        }

    def audience(self, slug: str) -> dict[str, Any]:
        """The PRD 44 read model for the fixture campaign (no members yet)."""
        row = self._row(slug)
        summary = audience_summary(row)
        list_id = str(row.get("list_id") or "")
        rows = summary["rows"]
        audience = summary["audience"]
        will_send = summary["will_send"]
        empty = summary["audience"] == 0
        if self.audience_rows:
            rows = [dict(item) for item in self.audience_rows]
            audience = len(rows)
            will_send = sum(
                1 for item in rows if not item.get("skip") and item.get("email")
            )
            empty = audience == 0
        if self.will_send_override is not None:
            will_send = self.will_send_override
        return {
            "campaign": {
                "slug": str(row.get("slug") or ""),
                "name": str(row.get("name") or ""),
                "year": row.get("year"),
            },
            "list": {
                "id": list_id,
                "name": str(row.get("list_name") or list_id),
                "saved": False,
                "source": "",
                "built_at": "",
                "used_by": 0,
                "count": audience,
            },
            "audience": audience,
            "skipped": summary["skipped"],
            "will_send": will_send,
            "reasons": summary["reasons"],
            "rows": rows,
            "contacted_detail": summary["contacted_detail"],
            "contacted_hint": summary["contacted_hint"],
            "domain_header": "First year",
            "empty": empty,
            "show_import": False,
            "preview": None,
            "import_counts": None,
        }

    # -- audience writes (PRD 54's executor calls the same routes) ---------

    def audience_add(
        self,
        slug: str,
        *,
        kind: str = "person",
        member_id: str = "",
        name: str = "",
        email: str = "",
        org_kind: str = "",
    ) -> dict[str, Any]:
        """Add one existing roster reference, as the real store does."""
        row = self._row(slug)
        clean_kind = "org" if str(kind).lower().startswith("org") else "person"
        identifier = str(member_id or "").strip()
        if not identifier:
            raise AudienceError("invalid_member", "No roster row has that id.")
        members = [
            dict(item) for item in row.get("members") or [] if isinstance(item, dict)
        ]
        if any(
            str(item.get("kind")) == clean_kind
            and str(item.get("id")) == identifier
            for item in members
        ):
            raise AudienceError(
                "already_member", "That roster row is already on this list."
            )
        members.append({"kind": clean_kind, "id": identifier})
        row["members"] = members
        self.writes.append("audience_add")
        return self.audience(slug)

    def audience_remove(self, slug: str, ids: Any) -> dict[str, Any]:
        """Remove membership only; the roster is not this fake's business."""
        row = self._row(slug)
        wanted = {str(value) for value in ids if str(value)}
        kept = [
            dict(item)
            for item in row.get("members") or []
            if isinstance(item, dict)
            and str(item.get("id")) not in wanted
            and f"{item.get('kind')}:{item.get('id')}" not in wanted
        ]
        if len(kept) == len(row.get("members") or []):
            raise AudienceError(
                "not_found", "None of those rows are on this campaign's list."
            )
        row["members"] = kept
        self.writes.append("audience_remove")
        return self.audience(slug)

    # -- template tab (PRD 45) -------------------------------------------

    def template_view(
        self, slug: str, audience: Optional[dict[str, Any]] = None
    ) -> dict[str, Any]:
        """The real view model, reading the temp template dir the test sets."""
        row = self._row(slug)
        template_id = str(row.get("template_id") or "")
        subject = str((row.get("email_defaults") or {}).get("subject") or "")
        files = templates_store.list_templates()
        has_file = bool(template_id) and templates_store.exists(template_id)
        body = templates_store.read(template_id) if has_file else ""
        plain = templates_store.read_plain_text(template_id) if has_file else None
        saved_at = next(
            (item["saved_at"] for item in files if item["id"] == template_id), None
        )
        if audience is None:
            audience = self.audience(slug)
        checks = (
            template_checks.check_template(body, subject, plain_text=plain)
            if has_file
            else []
        )
        return {
            "campaign": {
                "slug": str(row.get("slug") or ""),
                "name": str(row.get("name") or ""),
                "year": row.get("year"),
            },
            "id": template_id,
            "name": str(row.get("template_name") or template_id),
            "subject": subject,
            "has": bool(template_id),
            "has_file": has_file,
            "file": f"{template_id}.html" if template_id else "",
            "html": body,
            "bytes": len(body.encode("utf-8")),
            "saved_at": saved_at,
            "saved_label": (
                saved_at.strftime("%d %b %H:%M") if saved_at is not None else ""
            ),
            "templates": [
                {**item, "selected": item["id"] == template_id} for item in files
            ],
            "used_by": sum(
                1 for item in self.rows if item.get("template_id") == template_id
            )
            if template_id
            else 0,
            "recipients": int(audience.get("audience") or 0),
            "recipient": first_recipient(audience),
            "checks": checks,
            "errors": template_checks.count_level(checks, template_checks.ERROR),
            "warnings": template_checks.count_level(checks, template_checks.WARN),
            "fields": template_checks.KNOWN_FIELDS,
        }

    def bind_template(
        self, slug: str, name: str, subject: Optional[str] = None
    ) -> dict[str, Any]:
        clean = templates_store.normalize_name(name)
        if not templates_store.exists(clean):
            raise CampaignError(
                "template_not_found", f"No template file is named {clean}.html."
            )
        row = self._row(slug)
        row["template_id"] = clean
        row["template_name"] = clean
        if subject is not None:
            defaults = dict(row.get("email_defaults") or {})
            defaults["subject"] = str(subject)
            row["email_defaults"] = defaults
        self.writes.append("bind_template")
        return dict(row)

    def template_saved(
        self, slug: str, template_id: str, *, subject: Optional[str] = None
    ) -> None:
        row = self._row(slug)
        if subject is not None and row.get("template_id") == template_id:
            defaults = dict(row.get("email_defaults") or {})
            defaults["subject"] = str(subject)
            row["email_defaults"] = defaults
        self.writes.append("template_saved")

    def duplicate_template(self, slug: str, name: str) -> str:
        new_id = templates_store.duplicate(name)
        row = self._row(slug)
        row["template_id"] = new_id
        row["template_name"] = new_id
        self.writes.append("duplicate_template")
        return new_id

    # -- pipeline (PRD 46) -------------------------------------------------

    def queue_view(
        self,
        slug: str,
        *,
        audience: Optional[dict[str, Any]] = None,
        now: Any = None,
        limit: int = 8,
    ) -> dict[str, Any]:
        row = self._row(slug)
        if audience is None:
            audience = self.audience(slug)
        return pipeline.queue_view(
            row, audience, events=[], runs=[], now=now, limit=limit
        )

    def set_delivery(
        self, slug: str, delivery: dict[str, Any]
    ) -> dict[str, Any]:
        row = self._row(slug)
        row["delivery"] = dict(delivery)
        self.writes.append("set_delivery")
        return dict(row)

    def set_state(self, slug: str, state: str) -> dict[str, Any]:
        row = self._row(slug)
        row["state"] = state
        self.writes.append("set_state")
        return dict(row)

    # -- verbs ------------------------------------------------------------

    def create(self, doc: dict[str, Any]) -> dict[str, Any]:
        name = str(doc.get("name") or "").strip()
        if not name:
            raise CampaignError("invalid_name", "A campaign needs a name.")
        kind = str(doc.get("kind") or "").strip()
        if kind != self.SECTION_KIND:
            raise CampaignError("invalid_kind", "Choose a campaign kind.")
        slug = str(doc.get("slug") or "").strip() or slugify(name)
        if any(row.get("slug") == slug for row in self.rows):
            raise CampaignError(
                "duplicate_slug",
                f"A campaign with the slug {slug!r} already exists. Pick another name.",
            )
        row = {
            "slug": slug,
            "name": name,
            "kind": kind,
            "status": "draft",
            "year": int(doc.get("year") or 2026),
        }
        for key in (
            "list_id",
            "list_name",
            "template_id",
            "template_name",
            "delivery",
            "audience",
            "email_defaults",
        ):
            if doc.get(key) not in (None, ""):
                row[key] = doc[key]
        self.rows.append(row)
        self.sends.setdefault(slug, [])
        self.writes.append("create")
        return dict(row)

    def rename(self, slug: str, name: str) -> dict[str, Any]:
        clean = str(name or "").strip()
        if not clean:
            raise CampaignError("invalid_name", "A campaign needs a name.")
        row = self._row(slug)
        row["name"] = clean
        self.writes.append("rename")
        return dict(row)

    def duplicate(self, slug: str) -> str:
        source = self._row(slug)
        candidate = f"{slug}-copy"
        number = 2
        while any(row.get("slug") == candidate for row in self.rows):
            candidate = f"{slug}-copy-{number}"
            number += 1
        copy = {
            key: value
            for key, value in source.items()
            if key != "slug"
        }
        copy["slug"] = candidate
        copy["status"] = "draft"
        self.rows.append(copy)
        self.sends[candidate] = []
        self.writes.append("duplicate")
        return candidate

    def delete(self, slug: str, *, confirm: bool = False) -> dict[str, Any]:
        if not confirm:
            raise CampaignError(
                "confirmation_required", "Delete needs an explicit confirmation."
            )
        row = self._row(slug)
        sends = len(self.sends.pop(slug, []))
        self.rows.remove(row)
        self.writes.append("delete")
        return {"slug": slug, "name": str(row.get("name") or ""), "sends": sends}


@pytest.fixture()
def campaign_store() -> FakeCampaignStore:
    return FakeCampaignStore()


@pytest.fixture()
def sparse_campaign_store() -> FakeCampaignStore:
    """One campaign with no list and no template, one that binds both."""
    data = _campaign_fixture()
    rows = [dict(row) for row in data["campaigns"][:2]]
    rows.append(
        {
            "slug": "bare-draft",
            "name": "Bare draft",
            "kind": "volunteer_recruitment",
            "status": "draft",
            "year": 2026,
        }
    )
    sends = {
        slug: list(states)
        for slug, states in data["sends"].items()
        if slug in {row["slug"] for row in rows}
    }
    return FakeCampaignStore(rows=rows, sends=sends)
