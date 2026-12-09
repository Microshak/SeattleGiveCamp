"""Mongo-backed stores for the two rosters (PRD 42).

The routes depend on these objects, so tests can inject a fake with the same
methods and never open a connection.  Nothing here runs a query at import time.
"""

from __future__ import annotations

from typing import Any, Optional

from app.rosters import changed_fields
from sgc.normalize import normalize_email, normalize_name, slugify
from sgc.repo import campaigns, forms, outreach, people, settings as settings_repo
from sgc.repo import organizations as orgs_repo
from sgc.repo.people import roster_page as people_page
from sgc.repo.organizations import roster_page as orgs_page


def _email_items(document: dict[str, Any]) -> list[str]:
    return [
        str(item.get("address_normalized") or "")
        for item in document.get("emails") or []
        if item.get("address_normalized")
    ]


def _first_email(document: dict[str, Any]) -> str:
    for item in document.get("emails") or []:
        address = str(item.get("address") or "").strip()
        if address:
            return address
    return ""


def _when(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, str):
        return value
    try:
        return value.strftime("%d %b")
    except AttributeError:  # pragma: no cover - defensive
        return str(value)


def _send_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "campaign": str(row.get("campaign_slug") or "—"),
        "channel": str(row.get("channel") or "—"),
        "status": str(row.get("status") or "—"),
        "when": _when(row.get("at") or row.get("created_at")),
    }


def _campaign_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "slug": str(row.get("slug") or ""),
        "name": str(row.get("name") or row.get("slug") or ""),
        "year": row.get("year"),
    }


def _email_item(address: str, previous: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    item = {
        "address": address,
        "address_normalized": normalize_email(address),
        "status": "unverified",
        "source": "manual",
    }
    if previous and previous.get("address_normalized") == item["address_normalized"]:
        item["status"] = previous.get("status", "unverified")
        item["source"] = previous.get("source", "manual")
    return item


class PeopleStore:
    """The volunteer roster's read/write path."""

    def _row(self, document: dict[str, Any]) -> dict[str, Any]:
        name = document.get("name") or {}
        full = str(name.get("full") or "") if isinstance(name, dict) else str(name or "")
        roles = list(document.get("roles") or [])
        attributes = document.get("attributes") or {}
        stage = ""
        for candidate in ("volunteer", "alumni"):
            if candidate in roles:
                stage = candidate
                break
        if not stage and roles:
            stage = roles[0]
        return {
            "id": str(document["_id"]),
            "name": full,
            "email": _first_email(document),
            "first_year": attributes.get("first_year", ""),
            "stage": stage,
            "roles": roles,
        }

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
        documents, total = people_page(
            q=q or None,
            role=stage or None,
            year=year,
            missing_email=missing_email,
            ticket=ticket,
            ticket_present=ticket_present,
            sort=sort,
            direction=direction,
            page=page,
            per_page=per_page,
        )
        return [self._row(document) for document in documents], total

    def years(self) -> list[int]:
        return people.first_years()

    def stats(self) -> dict[str, int]:
        return {
            "total": people.count_people(),
            "volunteers": people.count_people(role="volunteer"),
            "alumni": people.count_people(role="alumni"),
            "missing_email": people.count_people(missing_email=True),
        }

    def get(self, person_id: str) -> Optional[dict[str, Any]]:
        document = people.get_person(person_id)
        return self._row(document) if document is not None else None

    def update(self, person_id: str, field_name: str, value: Any) -> Optional[dict[str, Any]]:
        document = people.get_person(person_id)
        if document is None:
            return None
        updates, unset = self._updates(document, field_name, value)
        if updates or unset:
            people.update_person(person_id, updates, unset=unset)
        return self.get(person_id)

    def add(
        self,
        *,
        name: str,
        email: str,
        first_year: Optional[int] = None,
        stage: str = "",
    ) -> dict[str, Any]:
        person_id = people.upsert_person(
            name,
            emails=[email] if email else [],
            roles=[stage] if stage else [],
        )
        if first_year:
            people.update_person(person_id, {"attributes.first_year": int(first_year)})
        row = self.get(str(person_id))
        if row is None:  # pragma: no cover - the insert just returned this id
            raise RuntimeError("the new person disappeared")
        return row

    def delete(self, person_id: str) -> bool:
        return people.delete_person(person_id)

    def references(self, person_id: str) -> dict[str, Any]:
        document = people.get_person(person_id)
        if document is None:
            return {"campaigns": [], "sends": [], "send_count": 0, "shown": 0}
        roles = list(document.get("roles") or [])
        send_count, sends = outreach.references_for_person(
            person_id, _email_items(document)
        )
        return {
            "campaigns": [
                _campaign_row(row) for row in campaigns.list_for_roles(roles)
            ],
            "sends": [_send_row(row) for row in sends],
            "send_count": send_count,
            "shown": len(sends),
        }

    def find_for_import(
        self, *, name: str = "", email: str = ""
    ) -> Optional[dict[str, Any]]:
        document = people.find_person_for_import(email=email, name=name)
        return self._row(document) if document is not None else None

    def apply_import(self, record: dict[str, Any]) -> str:
        document = people.find_person_for_import(
            email=record.get("email"), name=record.get("name")
        )
        if document is None:
            self.add(
                name=record["name"],
                email=record.get("email") or "",
                first_year=record.get("first_year"),
                stage=record.get("stage") or "",
            )
            return "new"
        existing = self._row(document)
        changes = changed_fields("volunteer", existing, record)
        if not changes:
            return "duplicate"
        updates: dict[str, Any] = {}
        unset: list[str] = []
        for field_name in changes:
            if field_name == "stage":
                roles = list(document.get("roles") or [])
                if record["stage"] not in roles:
                    roles.append(record["stage"])
                updates["roles"] = roles
                continue
            value = record.get(field_name)
            if field_name == "first_year" and value in (None, ""):
                unset.append("attributes.first_year")
                continue
            field_updates, field_unset = self._updates(document, field_name, value)
            updates.update(field_updates)
            unset.extend(field_unset)
        people.update_person(document["_id"], updates, unset=unset)
        return "updated"

    def _updates(
        self, document: dict[str, Any], field_name: str, value: Any
    ) -> tuple[dict[str, Any], list[str]]:
        if field_name == "name":
            return {
                "name": {"full": str(value)},
                "name_normalized": normalize_name(value),
            }, []
        if field_name == "email":
            emails = list(document.get("emails") or [])
            if not value:
                return {"emails": emails[1:]}, []
            item = _email_item(str(value), emails[0] if emails else None)
            return {"emails": [item, *emails[1:]]}, []
        if field_name == "first_year":
            if value in (None, ""):
                return {}, ["attributes.first_year"]
            return {"attributes.first_year": int(value)}, []
        if field_name == "stage":
            return {"roles": [str(value)]}, []
        raise ValueError(f"unknown person field: {field_name!r}")


class OrganizationsStore:
    """The nonprofit roster's read/write path."""

    KIND = "nonprofit"

    def _row(self, document: dict[str, Any]) -> dict[str, Any]:
        address = document.get("address") or {}
        attributes = document.get("attributes") or {}
        pipeline = document.get("pipeline") or {}
        return {
            "id": str(document["_id"]),
            "name": str(document.get("name") or ""),
            "city": str(address.get("city") or ""),
            "email": _first_email(document),
            "irs_status": str(attributes.get("irs_status") or ""),
            "stage": str(pipeline.get("stage") or ""),
        }

    def contacted_emails(self) -> set[str]:
        """Addresses with a send in any campaign that targets nonprofits."""
        emails: set[str] = set()
        for slug in campaigns.slugs_for_kind(self.KIND):
            emails.update(outreach.contacted_emails(slug))
        return emails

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
        documents, total = orgs_page(
            kind=self.KIND,
            q=q or None,
            state=state or None,
            irs_status=irs_status or None,
            stage=stage or None,
            contacted=contacted,
            contacted_emails=self.contacted_emails() if contacted is not None else None,
            sort=sort,
            direction=direction,
            page=page,
            per_page=per_page,
        )
        return [self._row(document) for document in documents], total

    def stats(self) -> dict[str, Any]:
        emails = self.contacted_emails()
        total = orgs_repo.count_orgs(kind=self.KIND)
        contacted = orgs_repo.count_orgs(
            kind=self.KIND, contacted=True, contacted_emails=emails
        )
        irs_counts = {
            status: orgs_repo.count_orgs(kind=self.KIND, irs_status=status)
            for status in ("Active", "Delinquent", "Merged")
        }
        return {
            "total": total,
            "wa": orgs_repo.count_orgs(kind=self.KIND, state="WA"),
            "or": orgs_repo.count_orgs(kind=self.KIND, state="OR"),
            "contacted": contacted,
            "not_contacted": max(0, total - contacted),
            "sends": outreach.count_for_campaigns(
                campaigns.slugs_for_kind(self.KIND)
            ),
            "irs": irs_counts,
        }

    def get(self, org_id: str) -> Optional[dict[str, Any]]:
        document = orgs_repo.get_org(org_id)
        return self._row(document) if document is not None else None

    def update(self, org_id: str, field_name: str, value: Any) -> Optional[dict[str, Any]]:
        document = orgs_repo.get_org(org_id)
        if document is None:
            return None
        updates, unset = self._updates(document, field_name, value)
        if updates or unset:
            orgs_repo.update_org(org_id, updates, unset=unset)
        return self.get(org_id)

    def add(
        self,
        *,
        name: str,
        city: str = "",
        email: str = "",
        irs_status: str = "",
    ) -> dict[str, Any]:
        attributes = {"irs_status": irs_status} if irs_status else None
        org_id = orgs_repo.upsert_org(
            self.KIND,
            name,
            city=city or None,
            emails=[email] if email else [],
            attributes=attributes,
        )
        row = self.get(str(org_id))
        if row is None:  # pragma: no cover - the insert just returned this id
            raise RuntimeError("the new organization disappeared")
        return row

    def delete(self, org_id: str) -> bool:
        return orgs_repo.delete_org(org_id)

    def references(self, org_id: str) -> dict[str, Any]:
        document = orgs_repo.get_org(org_id)
        if document is None:
            return {"campaigns": [], "sends": [], "send_count": 0, "shown": 0}
        send_count, sends = outreach.references_for_emails(
            _email_items(document)
        )
        return {
            "campaigns": [
                _campaign_row(row)
                for row in campaigns.list_for_kind(self.KIND)
            ],
            "sends": [_send_row(row) for row in sends],
            "send_count": send_count,
            "shown": len(sends),
        }

    def find_for_import(
        self, *, name: str = "", email: str = ""
    ) -> Optional[dict[str, Any]]:
        document = orgs_repo.find_org_for_import(
            kind=self.KIND, email=email, name=name
        )
        return self._row(document) if document is not None else None

    def apply_import(self, record: dict[str, Any]) -> str:
        document = orgs_repo.find_org_for_import(
            kind=self.KIND, email=record.get("email"), name=record.get("name")
        )
        if document is None:
            self.add(
                name=record["name"],
                city=record.get("city") or "",
                email=record.get("email") or "",
                irs_status=record.get("irs_status") or "",
            )
            return "new"
        existing = self._row(document)
        changes = changed_fields("nonprofit", existing, record)
        if not changes:
            return "duplicate"
        updates: dict[str, Any] = {}
        unset: list[str] = []
        for field_name in changes:
            field_updates, field_unset = self._updates(
                document, field_name, record.get(field_name)
            )
            updates.update(field_updates)
            unset.extend(field_unset)
        orgs_repo.update_org(document["_id"], updates, unset=unset)
        return "updated"

    def _updates(
        self, document: dict[str, Any], field_name: str, value: Any
    ) -> tuple[dict[str, Any], list[str]]:
        if field_name == "name":
            return {
                "name": str(value),
                "name_normalized": normalize_name(value),
                "slug": slugify(value),
            }, []
        if field_name == "city":
            if not value:
                return {}, ["address.city"]
            return {"address.city": str(value)}, []
        if field_name == "email":
            emails = list(document.get("emails") or [])
            if not value:
                return {"emails": emails[1:]}, []
            item = _email_item(str(value), emails[0] if emails else None)
            return {"emails": [item, *emails[1:]]}, []
        if field_name == "irs_status":
            if not value:
                return {}, ["attributes.irs_status"]
            return {"attributes.irs_status": str(value)}, []
        raise ValueError(f"unknown organization field: {field_name!r}")


class NotesStore:
    """The provenance notes are a markdown string in ``settings``."""

    KEY = "nonprofit_notes"

    def get(self) -> str:
        value = settings_repo.get_setting(self.KEY, "")
        return value if isinstance(value, str) else str(value)

    def save(self, value: str) -> None:
        settings_repo.set_setting(self.KEY, value)

    def sources(self) -> dict[str, Any]:
        return {
            "organizations": orgs_repo.count_orgs(kind="nonprofit"),
            "sends": outreach.count_for_campaigns(
                campaigns.slugs_for_kind("nonprofit")
            ),
            "forms": len(forms.list_forms()),
        }


def get_people_store() -> PeopleStore:
    return PeopleStore()


def get_organizations_store() -> OrganizationsStore:
    return OrganizationsStore()


def get_notes_store() -> NotesStore:
    return NotesStore()

