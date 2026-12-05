"""Repository for the ``organizations`` collection."""

from __future__ import annotations

from typing import Any, Iterable, Optional

from bson import ObjectId

from sgc.db import get_db
from sgc.normalize import normalize_domain, normalize_name, org_dedupe_key, slugify
from sgc.repo._util import (
    as_object_id,
    envelope,
    legacy_tuple,
    merge_emails,
    merge_legacy,
    merge_mapping,
    merge_phones,
    normalize_email,
    utcnow,
)


def _coll():
    return get_db()["organizations"]


def _build_email_filter(address: str) -> dict[str, Any]:
    return {"emails.address_normalized": normalize_email(address)}


def upsert_org(
    kind: str,
    name: str,
    *,
    domain: Optional[str] = None,
    city: Optional[str] = None,
    emails: Optional[Iterable[Any]] = None,
    phones: Optional[Iterable[Any]] = None,
    attributes: Optional[dict[str, Any]] = None,
    pipeline: Optional[dict[str, Any]] = None,
    legacy: Optional[Iterable[dict[str, Any]]] = None,
) -> ObjectId:
    """Create or merge an organization by ``kind`` + ``dedupe_key``.

    Arrays are merged by normalized value, provenance tuples are appended
    uniquely, and no existing non-empty field is blanked.  The first-seen
    display name wins so a scraper cannot rename a reviewed record.
    """
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("organization name is required")
    key = org_dedupe_key(kind, clean_name, domain=domain, city=city)
    now = utcnow()
    existing = _coll().find_one({"kind": kind, "dedupe_key": key})
    email_items = merge_emails([], emails)
    phone_items = merge_phones([], phones)

    if existing is None:
        doc: dict[str, Any] = {
            "kind": kind,
            "name": clean_name,
            "name_normalized": normalize_name(clean_name),
            "dedupe_key": key,
            "slug": slugify(clean_name),
            "created_at": now,
            "updated_at": now,
            "schema_version": 1,
        }
        clean_domain = normalize_domain(domain) or (
            normalize_domain(email_items[0]["address"]) if email_items else ""
        )
        if clean_domain:
            doc["domain_normalized"] = clean_domain
        if email_items:
            doc["emails"] = email_items
        if phone_items:
            doc["phones"] = phone_items
        if attributes:
            doc["attributes"] = merge_mapping({}, attributes)
        if pipeline:
            doc["pipeline"] = merge_mapping({}, pipeline)
        if city:
            doc["address"] = {"city": city}
        if legacy:
            doc["legacy"] = merge_legacy([], legacy)
        return _coll().insert_one(doc).inserted_id

    updates: dict[str, Any] = {"updated_at": now}
    merged_emails = merge_emails(existing.get("emails", []), emails)
    merged_phones = merge_phones(existing.get("phones", []), phones)
    if merged_emails:
        updates["emails"] = merged_emails
    if merged_phones:
        updates["phones"] = merged_phones
    clean_domain = normalize_domain(domain) or (
        normalize_domain(merged_emails[0]["address"]) if merged_emails else ""
    )
    if clean_domain and not existing.get("domain_normalized"):
        updates["domain_normalized"] = clean_domain
    if attributes:
        updates["attributes"] = merge_mapping(existing.get("attributes"), attributes)
    if pipeline:
        updates["pipeline"] = merge_mapping(existing.get("pipeline"), pipeline)
    if city and not (existing.get("address") or {}).get("city"):
        updates["address"] = {**existing.get("address", {}), "city": city}
    merged_legacy = merge_legacy(existing.get("legacy", []), legacy)
    if merged_legacy != existing.get("legacy", []):
        updates["legacy"] = merged_legacy
    if set(updates) - {"updated_at"}:
        _coll().update_one({"_id": existing["_id"]}, {"$set": updates})
    else:
        _coll().update_one({"_id": existing["_id"]}, {"$set": {"updated_at": now}})
    return existing["_id"]


def get_org(org_id: str | ObjectId) -> Optional[dict[str, Any]]:
    oid = as_object_id(org_id)
    return _coll().find_one({"_id": oid}) if oid else None


def find_orgs(
    kind: Optional[str] = None,
    has_email: Optional[bool] = None,
    stage: Optional[str] = None,
    tags: Optional[Iterable[str]] = None,
    limit: Optional[int] = None,
) -> list[dict[str, Any]]:
    query: dict[str, Any] = {}
    if kind:
        query["kind"] = kind
    if has_email is True:
        query["emails.0.address_normalized"] = {"$exists": True, "$ne": ""}
    elif has_email is False:
        query["$or"] = [
            {"emails": {"$exists": False}},
            {"emails.0": {"$exists": False}},
        ]
    if stage:
        query["pipeline.stage"] = stage
    if tags:
        query["tags"] = {"$all": list(tags)}
    cursor = _coll().find(query).sort([("name_normalized", 1), ("_id", 1)])
    if limit:
        cursor = cursor.limit(int(limit))
    return list(cursor)


def find_org_by_domain(domain: str) -> Optional[dict[str, Any]]:
    clean = normalize_domain(domain)
    if not clean:
        return None
    return _coll().find_one({"domain_normalized": clean})


def add_note(org_id: str | ObjectId, text: str, by: str) -> bool:
    oid = as_object_id(org_id)
    if not oid:
        return False
    result = _coll().update_one(
        {"_id": oid},
        {
            "$push": {"notes": {"text": text, "at": utcnow(), "by": by, "source": "manual"}},
            "$set": {"updated_at": utcnow()},
        },
    )
    return result.matched_count == 1


def set_pipeline(org_id: str | ObjectId, *, stage: Optional[str] = None, priority: Optional[int] = None, **kw: Any) -> bool:
    oid = as_object_id(org_id)
    if not oid:
        return False
    values: dict[str, Any] = {}
    if stage is not None:
        values["pipeline.stage"] = stage
    if priority is not None:
        values["pipeline.priority"] = int(priority)
    for key, value in kw.items():
        if value is not None:
            values[f"pipeline.{key}"] = value
    values["updated_at"] = utcnow()
    result = _coll().update_one({"_id": oid}, {"$set": values})
    return result.matched_count == 1


def set_email_status(
    org_id: str | ObjectId, address: str, status: str, detail: Optional[str] = None
) -> bool:
    oid = as_object_id(org_id)
    normalized = normalize_email(address)
    if not oid or not normalized:
        return False
    set_fields: dict[str, Any] = {
        "emails.$[e].status": status,
        "updated_at": utcnow(),
    }
    if detail is not None:
        set_fields["emails.$[e].detail"] = detail
    if status.startswith("verified"):
        set_fields["emails.$[e].verified_at"] = utcnow()
    if status == "bounced":
        set_fields["emails.$[e].last_bounced_at"] = utcnow()
    result = _coll().update_one(
        {"_id": oid, "emails.address_normalized": normalized},
        {"$set": set_fields},
        array_filters=[{"e.address_normalized": normalized}],
    )
    return result.matched_count == 1


def set_do_not_contact(org_id: str | ObjectId, flag: bool) -> bool:
    oid = as_object_id(org_id)
    if not oid:
        return False
    result = _coll().update_one(
        {"_id": oid}, {"$set": {"do_not_contact": bool(flag), "updated_at": utcnow()}}
    )
    return result.matched_count == 1


def add_tag(org_id: str | ObjectId, tag: str) -> bool:
    oid = as_object_id(org_id)
    if not oid:
        return False
    result = _coll().update_one(
        {"_id": oid}, {"$addToSet": {"tags": tag}, "$set": {"updated_at": utcnow()}}
    )
    return result.matched_count == 1
