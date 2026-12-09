"""Repository for the ``suppressions`` collection.

A bounce is recorded here; it never deletes the prospect and never depends on a
row's position.  Soft bounces can expire; hard bounces stay active.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Optional

from bson import ObjectId

from sgc.db import get_db
from sgc.normalize import normalize_email
from sgc.repo._util import utcnow

SOFT_BOUNCE_DAYS = 90


def _coll():
    return get_db()["suppressions"]


def suppress(
    email: str,
    reason: str,
    *,
    detail: Optional[str] = None,
    source: Optional[str] = None,
    campaign_slug: Optional[str] = None,
    expires_at: Optional[datetime] = None,
) -> ObjectId:
    """Create or re-activate one suppression (idempotent by email)."""
    normalized = normalize_email(email)
    if not normalized:
        raise ValueError(f"cannot suppress invalid email: {email!r}")
    now = utcnow()
    if reason == "soft_bounce" and expires_at is None:
        expires_at = now + timedelta(days=SOFT_BOUNCE_DAYS)
    values: dict[str, Any] = {
        "reason": reason,
        "at": now,
        "active": True,
        "updated_at": now,
        "expires_at": expires_at,
    }
    if detail is not None:
        values["detail"] = detail
    if source is not None:
        values["source"] = source
    if campaign_slug is not None:
        values["campaign_slug"] = campaign_slug
    result = _coll().update_one(
        {"email_normalized": normalized},
        {"$set": values, "$setOnInsert": {"created_at": now, "schema_version": 1}},
        upsert=True,
    )
    if result.upserted_id is not None:
        return result.upserted_id
    existing = _coll().find_one({"email_normalized": normalized}, {"_id": 1})
    if existing is None:  # pragma: no cover - defensive
        raise RuntimeError(f"suppression for {normalized!r} vanished during upsert")
    return existing["_id"]


def unsuppress(email: str) -> bool:
    normalized = normalize_email(email)
    if not normalized:
        return False
    result = _coll().update_one(
        {"email_normalized": normalized},
        {"$set": {"active": False, "updated_at": utcnow()}},
    )
    return result.matched_count == 1


def is_suppressed(email: str) -> bool:
    normalized = normalize_email(email)
    if not normalized:
        return False
    now = utcnow()
    return (
        _coll().find_one(
            {
                "email_normalized": normalized,
                "active": True,
                "$or": [{"expires_at": None}, {"expires_at": {"$gt": now}}],
            }
        )
        is not None
    )


def active_emails() -> set[str]:
    now = utcnow()
    return set(
        _coll().distinct(
            "email_normalized",
            {
                "active": True,
                "$or": [{"expires_at": None}, {"expires_at": {"$gt": now}}],
            },
        )
    )


def get_suppression(email: str) -> Optional[dict[str, Any]]:
    normalized = normalize_email(email)
    return _coll().find_one({"email_normalized": normalized}) if normalized else None


def list_suppressions(limit: Optional[int] = None, active_only: bool = False) -> list[dict[str, Any]]:
    query = {"active": True} if active_only else {}
    cursor = _coll().find(query).sort([("at", -1), ("_id", 1)])
    if limit:
        cursor = cursor.limit(int(limit))
    return list(cursor)


def active_rows() -> list[dict[str, Any]]:
    """The suppressions that block a send right now, expiry included.

    ``list_suppressions(active_only=True)`` does not look at ``expires_at``; the
    audience breakdown needs the same rule :func:`active_emails` uses, so it can
    label a row "bounced" instead of merely knowing the address is blocked.
    """
    now = utcnow()
    return list(
        _coll().find(
            {
                "active": True,
                "$or": [{"expires_at": None}, {"expires_at": {"$gt": now}}],
            }
        )
    )


def reactivate_expired() -> int:
    """Optional maintenance helper: re-enable soft bounces past ``expires_at``."""
    now = utcnow()
    result = _coll().update_many(
        {"active": False, "reason": "soft_bounce", "expires_at": {"$lte": now}},
        {"$set": {"active": True, "updated_at": now}},
    )
    return result.modified_count
