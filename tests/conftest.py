"""Shared pytest fixtures.

Repository tests use a live Atlas connection against ``sgc_test`` and are
skipped (not failed) when credentials are unavailable.  They never touch the
production ``sgc`` database.
"""

from __future__ import annotations

import csv
import os
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

import pytest

from app.rosters import changed_fields
from sgc.config import load_settings
from sgc.db import get_db, ping, reset_client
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
