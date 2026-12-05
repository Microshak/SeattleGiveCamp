"""Repository for the ``people`` collection."""

from __future__ import annotations

from typing import Any, Iterable, Optional

from bson import ObjectId

from sgc.db import get_db
from sgc.normalize import normalize_name, person_dedupe_key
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
