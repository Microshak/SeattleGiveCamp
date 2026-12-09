"""Repository for the ``channels`` registry and send queue."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sgc.db import get_db
from sgc.repo._util import utcnow


def _coll():
    return get_db()["channels"]


def next_channel(campaign_slug: str, platform: Optional[str] = None) -> Optional[dict[str, Any]]:
    """First drafted channel by explicit priority then ``_id`` (legacy order)."""
    query: dict[str, Any] = {
        "campaign_slug": campaign_slug,
        "status": "drafted",
        "copy.text": {"$nin": ["", None]},
    }
    if platform:
        query["platform"] = platform
    return _coll().find_one(query, sort=[("priority", 1), ("_id", 1)])


def list_channels(
    campaign_slug: Optional[str] = None, status: Optional[str] = None
) -> list[dict[str, Any]]:
    query: dict[str, Any] = {}
    if campaign_slug:
        query["campaign_slug"] = campaign_slug
    if status:
        query["status"] = status
    return list(_coll().find(query).sort([("priority", 1), ("_id", 1)]))


def get_channel(channel_id: str) -> Optional[dict[str, Any]]:
    return _coll().find_one({"channel_id": channel_id})


def set_status(
    channel_id: str,
    status: str,
    *,
    posted_at: Optional[datetime] = None,
    skip_reason: Optional[str] = None,
    by: Optional[str] = None,
    note: Optional[str] = None,
) -> bool:
    values: dict[str, Any] = {"status": status, "updated_at": utcnow()}
    if posted_at is not None:
        values["posted_at"] = posted_at
    if skip_reason is not None:
        values["skip_reason"] = skip_reason
    if by is not None:
        values["posted_by"] = by
    update: dict[str, Any] = {"$set": values}
    if note:
        update["$push"] = {"notes": {"text": note, "at": utcnow(), "by": by or "autopilot"}}
    result = _coll().update_one({"channel_id": channel_id}, update)
    return result.matched_count == 1


def set_outcome(
    channel_id: str,
    status: str,
    *,
    posted_url: Optional[str] = None,
    outcome_reason: Optional[str] = None,
    posted_at: Optional[datetime] = None,
    by: Optional[str] = None,
) -> bool:
    """Record a human outcome on a community channel (PRD 48).

    ``posted`` carries the live URL; ``rejected`` and ``skipped`` carry the
    reason.  The reason is also copied to the legacy ``skip_reason`` field so
    the old deck keeps reading the same story.  This is the only writer of
    ``posted_url``/``outcome_reason``.
    """
    values: dict[str, Any] = {
        "status": status,
        "posted_url": (posted_url or "").strip(),
        "outcome_reason": (outcome_reason or "").strip(),
        "updated_at": utcnow(),
    }
    if status in ("rejected", "skipped"):
        values["skip_reason"] = (outcome_reason or "").strip()
    if posted_at is not None:
        values["posted_at"] = posted_at
    if by is not None:
        values["posted_by"] = by
    result = _coll().update_one({"channel_id": channel_id}, {"$set": values})
    return result.matched_count == 1


def set_copy(channel_id: str, text: str, **meta: Any) -> bool:
    values: dict[str, Any] = {"copy.text": text, "updated_at": utcnow()}
    for key, value in meta.items():
        if value is not None:
            values[f"copy.{key}"] = value
    result = _coll().update_one({"channel_id": channel_id}, {"$set": values})
    return result.matched_count == 1


def record_run(
    channel_id: str, run_id: str, *, at: Optional[datetime] = None
) -> bool:
    """Point a channel at its latest browser run (PRD 47).

    Only ``last_run_at``/``last_run_id`` change: ``status`` stays the human's
    field, so a run can never mark a listing site posted by itself.
    """
    result = _coll().update_one(
        {"channel_id": channel_id},
        {
            "$set": {
                "last_run_at": at or utcnow(),
                "last_run_id": str(run_id),
                "updated_at": utcnow(),
            }
        },
    )
    return result.matched_count == 1


def upsert_seed(doc: dict[str, Any]) -> bool:
    """Insert a seed channel once; never overwrite copy/status/tracked_link.

    Returns True when a new document was inserted.
    """
    channel_id = doc.get("channel_id")
    if not channel_id:
        raise ValueError("channel seed requires channel_id")
    now = utcnow()
    seed = {k: v for k, v in doc.items() if k not in ("_id", "created_at", "updated_at")}
    seed.setdefault("schema_version", 1)
    result = _coll().update_one(
        {"channel_id": channel_id},
        {
            "$setOnInsert": {**seed, "created_at": now, "updated_at": now},
        },
        upsert=True,
    )
    return result.upserted_id is not None


def claim_next(campaign_slug: str, platform: Optional[str] = None) -> Optional[dict[str, Any]]:
    """Atomically claim the next drafted channel (claim before acting)."""
    query: dict[str, Any] = {
        "campaign_slug": campaign_slug,
        "status": "drafted",
        "copy.text": {"$nin": ["", None]},
    }
    if platform:
        query["platform"] = platform
    return _coll().find_one_and_update(
        query,
        {"$set": {"status": "sent", "posted_at": utcnow(), "posted_by": "autopilot"}},
        sort=[("priority", 1), ("_id", 1)],
        return_document=True,
    )
