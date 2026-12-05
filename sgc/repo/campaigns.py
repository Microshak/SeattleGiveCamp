"""Repository for the ``campaigns`` collection."""

from __future__ import annotations

from typing import Any, Optional

from bson import ObjectId

from sgc.db import get_db
from sgc.repo._util import utcnow


def _coll():
    return get_db()["campaigns"]


def get_campaign(slug: str) -> Optional[dict[str, Any]]:
    return _coll().find_one({"slug": slug})


def upsert_campaign(doc: dict[str, Any]) -> ObjectId:
    """Insert or update a campaign by ``slug``; returns its ``_id``."""
    if not doc.get("slug"):
        raise ValueError("campaign doc requires a slug")
    now = utcnow()
    payload = {k: v for k, v in doc.items() if k not in ("_id", "created_at", "updated_at")}
    payload["updated_at"] = now
    payload["schema_version"] = 1
    result = _coll().update_one(
        {"slug": doc["slug"]},
        {"$set": payload, "$setOnInsert": {"created_at": now}},
        upsert=True,
    )
    if result.upserted_id is not None:
        return result.upserted_id
    existing = _coll().find_one({"slug": doc["slug"]}, {"_id": 1})
    if existing is None:  # pragma: no cover - defensive
        raise RuntimeError(f"campaign {doc['slug']!r} vanished during upsert")
    return existing["_id"]


def list_campaigns(status: Optional[str] = None) -> list[dict[str, Any]]:
    query = {"status": status} if status else {}
    return list(_coll().find(query).sort([("year", -1), ("slug", 1)]))
