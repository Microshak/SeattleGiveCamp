"""Repository for the ``people`` collection."""

from __future__ import annotations

import re
from typing import Any, Iterable, Optional

from bson import ObjectId

from sgc.db import get_db
from sgc.normalize import normalize_email, normalize_name, person_dedupe_key
from sgc.repo._util import (
    as_object_id,
    merge_emails,
    merge_legacy,
    merge_phones,
    utcnow,
)


def _coll():
    return get_db()["people"]


def _name_doc(name: Any) -> dict[str, str]:
    if isinstance(name, dict):
        full = str(name.get("full") or "").strip()
        out = {k: str(v).strip() for k, v in name.items() if v}
        if full:
            out["full"] = full
        return out
    full = str(name or "").strip()
    if not full:
        return {}
    parts = full.split()
    out = {"full": full}
    if len(parts) == 1:
        out["first"] = parts[0]
    else:
        out["first"] = parts[0]
        out["last"] = " ".join(parts[1:])
    return out


def upsert_person(
    name: Any,
    *,
    emails: Optional[Iterable[Any]] = None,
    phones: Optional[Iterable[Any]] = None,
    roles: Optional[Iterable[str]] = None,
    legacy: Optional[Iterable[dict[str, Any]]] = None,
) -> ObjectId:
    """Create or merge a person by normalized email (first) or phone."""
    name_doc = _name_doc(name)
    full = name_doc.get("full") or ""
    if not full:
        raise ValueError("person name is required")
    email_items = merge_emails([], emails)
    phone_items = merge_phones([], phones)
    first_email = email_items[0]["address_normalized"] if email_items else None
    first_phone = phone_items[0]["e164"] if phone_items else None
    key = person_dedupe_key(full, first_email, first_phone)
    # PRD 25's people merge rule is email-first: rows sharing an address are one
    # person even when the display name differs.  The stored dedupe_key stays the
    # first-seen name|email pair so the unique index remains stable.
    existing = None
    if first_email:
        existing = _coll().find_one({"emails.address_normalized": first_email})
    if existing is None:
        existing = _coll().find_one({"dedupe_key": key})
    now = utcnow()
    if existing is None:
        doc: dict[str, Any] = {
            "name": name_doc,
            "name_normalized": normalize_name(full),
            "dedupe_key": key,
            "roles": list(dict.fromkeys(roles or [])),
            "created_at": now,
            "updated_at": now,
            "schema_version": 1,
        }
        if email_items:
            doc["emails"] = email_items
        if phone_items:
            doc["phones"] = phone_items
        if legacy:
            doc["legacy"] = merge_legacy([], legacy)
        return _coll().insert_one(doc).inserted_id

    merged_emails = merge_emails(existing.get("emails", []), emails)
    merged_phones = merge_phones(existing.get("phones", []), phones)
    merged_roles = list(dict.fromkeys([*(existing.get("roles") or []), *(roles or [])]))
    updates: dict[str, Any] = {"updated_at": now, "roles": merged_roles}
    if merged_emails:
        updates["emails"] = merged_emails
    if merged_phones:
        updates["phones"] = merged_phones
    merged_legacy = merge_legacy(existing.get("legacy", []), legacy)
    if merged_legacy != existing.get("legacy", []):
        updates["legacy"] = merged_legacy
    _coll().update_one({"_id": existing["_id"]}, {"$set": updates})
    return existing["_id"]


def add_role(person_id: str | ObjectId, role: str) -> bool:
    oid = as_object_id(person_id)
    if not oid:
        return False
    result = _coll().update_one(
        {"_id": oid}, {"$addToSet": {"roles": role}, "$set": {"updated_at": utcnow()}}
    )
    return result.matched_count == 1


def find_people(
    roles: Optional[Iterable[str]] = None, limit: Optional[int] = None
) -> list[dict[str, Any]]:
    query: dict[str, Any] = {}
    if roles:
        query["roles"] = {"$all": list(roles)}
    cursor = _coll().find(query).sort([("name_normalized", 1), ("_id", 1)])
    if limit:
        cursor = cursor.limit(int(limit))
    return list(cursor)


def get_person(person_id: str | ObjectId) -> Optional[dict[str, Any]]:
    oid = as_object_id(person_id)
    return _coll().find_one({"_id": oid}) if oid else None


def get_people(ids: Iterable[Any]) -> list[dict[str, Any]]:
    """Return the person rows for a set of ids (PRD 44's audience join)."""
    object_ids = [oid for oid in (as_object_id(value) for value in ids) if oid]
    if not object_ids:
        return []
    return list(_coll().find({"_id": {"$in": object_ids}}))


def find_person_match(
    *, name: Optional[str] = None, email: Optional[str] = None
) -> Optional[dict[str, Any]]:
    """Find a person for the audience's add row: exact pair, then email, then name.

    The pair is tried first so two roster rows that share an address stay
    distinguishable when both Name and Email are supplied (PRD 44 §7.2).
    """
    normalized_name = normalize_name(name) if name else ""
    normalized_email = normalize_email(email) if email else ""
    if normalized_name and normalized_email:
        found = _coll().find_one(
            {
                "name_normalized": normalized_name,
                "emails.address_normalized": normalized_email,
            }
        )
        if found is not None:
            return found
    if normalized_email:
        found = _coll().find_one({"emails.address_normalized": normalized_email})
        if found is not None:
            return found
    if normalized_name:
        return _coll().find_one({"name_normalized": normalized_name})
    return None


# ---------------------------------------------------------------------------
# Roster helpers (PRD 42)
# ---------------------------------------------------------------------------

#: Whitelisted sort keys for the roster; anything else falls back to name.
PERSON_SORTS: dict[str, str] = {
    "name": "name_normalized",
    "email": "emails.address_normalized",
    "first_year": "attributes.first_year",
    "stage": "roles",
    "updated": "updated_at",
}

MAX_PAGE_SIZE = 500


def _roster_query(
    *,
    q: Optional[str] = None,
    role: Optional[str] = None,
    year: Optional[int] = None,
    missing_email: bool = False,
    ticket: Optional[Iterable[str]] = None,
    ticket_present: bool = False,
) -> dict[str, Any]:
    """Build the roster filter without ever interpolating user text as a regex.

    ``ticket`` is the whitelisted spellings of one ticket bucket (PRD 49's
    volunteer report links here); ``ticket_present`` is the "any ticket type"
    filter.  Both come from ``sgc.reporting.TICKET_TYPES``, never from the URL.
    """
    clauses: list[dict[str, Any]] = []
    if role:
        clauses.append({"roles": role})
    if year is not None:
        clauses.append({"attributes.first_year": int(year)})
    spellings = [str(value) for value in (ticket or []) if value]
    if spellings:
        clauses.append({"attributes.ticket_type": {"$in": spellings}})
    elif ticket_present:
        clauses.append(
            {"attributes.ticket_type": {"$exists": True, "$nin": ["", None]}}
        )
    if missing_email:
        clauses.append(
            {
                "$or": [
                    {"emails": {"$exists": False}},
                    {"emails.0": {"$exists": False}},
                ]
            }
        )
    if q:
        pattern = {"$regex": re.escape(str(q).strip()), "$options": "i"}
        clauses.append(
            {
                "$or": [
                    {"name.full": pattern},
                    {"name_normalized": pattern},
                    {"emails.address": pattern},
                    {"emails.address_normalized": pattern},
                ]
            }
        )
    if not clauses:
        return {}
    if len(clauses) == 1:
        return clauses[0]
    return {"$and": clauses}


def roster_page(
    *,
    q: Optional[str] = None,
    role: Optional[str] = None,
    year: Optional[int] = None,
    missing_email: bool = False,
    ticket: Optional[Iterable[str]] = None,
    ticket_present: bool = False,
    sort: str = "name",
    direction: str = "asc",
    page: int = 1,
    per_page: int = 100,
) -> tuple[list[dict[str, Any]], int]:
    """Return one page of people plus the unpaged match count."""
    query = _roster_query(
        q=q,
        role=role,
        year=year,
        missing_email=missing_email,
        ticket=ticket,
        ticket_present=ticket_present,
    )
    total = _coll().count_documents(query)
    if total == 0:
        return [], 0
    key = PERSON_SORTS.get(sort, PERSON_SORTS["name"])
    order = -1 if str(direction).lower() in ("desc", "down", "-1") else 1
    page = max(1, int(page))
    per_page = max(1, min(int(per_page), MAX_PAGE_SIZE))
    cursor = (
        _coll()
        .find(query)
        .sort([(key, order), ("_id", 1)])
        .skip((page - 1) * per_page)
        .limit(per_page)
    )
    return list(cursor), total


def count_people(
    *,
    role: Optional[str] = None,
    missing_email: Optional[bool] = None,
    ticket: Optional[Iterable[str]] = None,
    ticket_present: bool = False,
) -> int:
    """Count everyone, or the subset matching a role / email / ticket rule."""
    return _coll().count_documents(
        _roster_query(
            role=role,
            missing_email=bool(missing_email) if missing_email is not None else False,
            ticket=ticket,
            ticket_present=ticket_present,
        )
    )


def update_person(
    person_id: str | ObjectId,
    updates: dict[str, Any],
    *,
    unset: Iterable[str] = (),
) -> bool:
    """Apply a partial update to one person; returns whether it matched."""
    oid = as_object_id(person_id)
    if not oid or (not updates and not unset):
        return False
    payload = dict(updates)
    payload["updated_at"] = utcnow()
    operation: dict[str, Any] = {"$set": payload}
    removed = {key: "" for key in unset}
    if removed:
        operation["$unset"] = removed
    result = _coll().update_one({"_id": oid}, operation)
    return result.matched_count == 1


def delete_person(person_id: str | ObjectId) -> bool:
    """Delete one person row.  The outreach ledger is never touched."""
    oid = as_object_id(person_id)
    if not oid:
        return False
    return _coll().delete_one({"_id": oid}).deleted_count == 1


def find_person_for_import(
    *, email: Optional[str] = None, name: Optional[str] = None
) -> Optional[dict[str, Any]]:
    """Find the row a CSV import would update: email first, then exact name."""
    normalized = normalize_email(email)
    if normalized:
        found = _coll().find_one({"emails.address_normalized": normalized})
        if found is not None:
            return found
    if name:
        return _coll().find_one({"name_normalized": normalize_name(name)})
    return None


def first_years() -> list[int]:
    """Distinct stored ``attributes.first_year`` values, ascending."""
    values = _coll().distinct("attributes.first_year")
    return sorted(int(value) for value in values if value)
