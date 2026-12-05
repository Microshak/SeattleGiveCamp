"""Repository for the immutable ``outreach`` ledger.

The contact contract is implemented here once:
``contacted_emails(campaign_slug)`` is the union of sent/delivered/replied events
for the campaign and every active suppression.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from sgc.db import get_db
from sgc.normalize import normalize_email
from sgc.repo._util import as_object_id, merge_legacy, utcnow


def _coll():
    return get_db()["outreach"]


def log_event(doc: dict[str, Any], *, on_duplicate: str = "skip") -> ObjectId:
    """Insert one contact event; duplicate ``event_key`` returns the existing id.

    ``on_duplicate="update"`` applies the incoming fields (except ``event_key``)
    to the existing document; the default ``"skip"`` never modifies it.
    """
    event_key = str(doc.get("event_key", "") or "").strip()
    if not event_key:
        raise ValueError("outreach event requires event_key")
    payload = {k: v for k, v in doc.items() if k not in ("_id", "created_at", "updated_at")}
    payload["event_key"] = event_key
    now = utcnow()
    payload["updated_at"] = now
    payload.setdefault("schema_version", 1)
    payload.setdefault("created_at", now)
    try:
        return _coll().insert_one(payload).inserted_id
    except DuplicateKeyError:
        existing = _coll().find_one({"event_key": event_key})
        if existing is None:  # pragma: no cover - race with a delete is impossible here
            raise
        if on_duplicate == "update":
            update = {k: v for k, v in payload.items() if k != "created_at"}
            _coll().update_one({"_id": existing["_id"]}, {"$set": update})
        elif on_duplicate not in ("skip", "ignore"):
            raise ValueError(f"unknown on_duplicate policy: {on_duplicate!r}")
        return existing["_id"]


def contacted_emails(campaign_slug: str) -> set[str]:
    """Emails already contacted for a campaign, including active suppressions."""
    from sgc.repo import suppressions

    emails = set(
        _coll().distinct(
            "recipient.email_normalized",
            {
                "campaign_slug": campaign_slug,
                "channel": "email",
                "status": {"$in": ["sent", "delivered", "replied"]},
                "recipient.email_normalized": {"$nin": ["", None]},
            },
        )
    )
    emails.update(suppressions.active_emails())
    return {email for email in emails if email}


def already_contacted(campaign_slug: str, email: str) -> bool:
    normalized = normalize_email(email)
    if not normalized:
        return False
    return normalized in contacted_emails(campaign_slug)


def last_sent_at(campaign_slug: str) -> Optional[datetime]:
    doc = _coll().find_one(
        {"campaign_slug": campaign_slug, "status": {"$in": ["sent", "delivered", "replied"]}},
        sort=[("at", -1)],
    )
    return doc.get("at") if doc else None


def events(
    campaign_slug: Optional[str] = None,
    channel: Optional[str] = None,
    limit: Optional[int] = None,
) -> list[dict[str, Any]]:
    query: dict[str, Any] = {}
    if campaign_slug:
        query["campaign_slug"] = campaign_slug
    if channel:
        query["channel"] = channel
    cursor = _coll().find(query).sort([("at", -1), ("_id", 1)])
    if limit:
        cursor = cursor.limit(int(limit))
    return list(cursor)


def claims_for(campaign_slug: str, *, older_than_minutes: Optional[int] = None) -> list[dict[str, Any]]:
    """Queued claims, optionally only ones older than the ambiguity window."""
    query: dict[str, Any] = {"campaign_slug": campaign_slug, "status": "queued"}
    if older_than_minutes is not None:
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=older_than_minutes)
        query["at"] = {"$lt": cutoff}
    return list(_coll().find(query))


def get_event(event_key: str) -> Optional[dict[str, Any]]:
    return _coll().find_one({"event_key": event_key})


def mark_event(
    event_key: str,
    *,
    status: str,
    at: Optional[datetime] = None,
    **fields: Any,
) -> bool:
    values: dict[str, Any] = {"status": status, "updated_at": utcnow()}
    if at is not None:
        values["at"] = at
    for key, value in fields.items():
        values[key] = value
    result = _coll().update_one({"event_key": event_key}, {"$set": values})
    return result.matched_count == 1


def merge_into_event(event_key: str, legacy_entries: Iterable[dict[str, Any]]) -> bool:
    existing = _coll().find_one({"event_key": event_key})
    if existing is None:
        return False
    merged = merge_legacy(existing.get("legacy", []), legacy_entries)
    _coll().update_one(
        {"_id": existing["_id"]},
        {"$set": {"legacy": merged, "updated_at": utcnow()}},
    )
    return True


def by_id(event_id: str | ObjectId) -> Optional[dict[str, Any]]:
    oid = as_object_id(event_id)
    return _coll().find_one({"_id": oid}) if oid else None
