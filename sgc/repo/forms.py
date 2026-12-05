"""Repository for the ``forms`` collection."""

from __future__ import annotations

from typing import Any, Optional

from sgc.db import get_db
from sgc.normalize import normalize_url
from sgc.repo._util import utcnow


def _coll():
    return get_db()["forms"]


def next_pending(limit: Optional[int] = None) -> list[dict[str, Any]]:
    cursor = _coll().find({"status": "pending"}).sort([("company", 1), ("_id", 1)])
    if limit:
        cursor = cursor.limit(int(limit))
    return list(cursor)


def mark_submitted(url_normalized: str, **meta: Any) -> bool:
    """Mark a form submitted and record the attempt.

    ``meta`` may contain ``at``, ``form_url``, ``error``, ``agent``.  A failure
    should call :func:`record_attempt` instead so the form stays pending.
    """
    key = normalize_url(url_normalized)
    if not key:
        return False
    now = utcnow()
    attempt = {
        "at": meta.pop("at", now),
        "status": meta.pop("status", "submitted"),
        "form_url": meta.pop("form_url", ""),
    }
    if meta.get("error"):
        attempt["error"] = meta.pop("error")
    values: dict[str, Any] = {
        "status": "submitted",
        "submitted_at": now,
        "updated_at": now,
    }
    if meta.get("agent"):
        values["agent"] = meta["agent"]
    result = _coll().update_one(
        {"url_normalized": key},
        {"$set": values, "$push": {"attempts": attempt}},
    )
    return result.matched_count == 1


def record_attempt(
    url_normalized: str,
    status: str,
    *,
    error: Optional[str] = None,
    form_url: Optional[str] = None,
    agent: Optional[str] = None,
) -> bool:
    """Append an attempt without changing the form's pending/submitted status."""
    key = normalize_url(url_normalized)
    if not key:
        return False
    now = utcnow()
    attempt: dict[str, Any] = {"at": now, "status": status}
    if error:
        attempt["error"] = str(error)
    if form_url:
        attempt["form_url"] = form_url
    values: dict[str, Any] = {"updated_at": now}
    if agent:
        values["agent"] = agent
    if status in ("failed", "skipped", "requires_w9"):
        values["status"] = status
    result = _coll().update_one(
        {"url_normalized": key}, {"$set": values, "$push": {"attempts": attempt}}
    )
    return result.matched_count == 1


def is_submitted(url_normalized: str) -> bool:
    key = normalize_url(url_normalized)
    if not key:
        return False
    doc = _coll().find_one({"url_normalized": key}, {"status": 1})
    return bool(doc and doc.get("status") == "submitted")


def get_form(url_normalized: str) -> Optional[dict[str, Any]]:
    key = normalize_url(url_normalized)
    return _coll().find_one({"url_normalized": key}) if key else None


def add_form(company: str, url: str, status: str = "pending") -> Optional[Any]:
    """Insert a form if its normalized URL is new; returns ``_id`` or None."""
    key = normalize_url(url)
    if not key:
        raise ValueError("form URL is required")
    now = utcnow()
    existing = _coll().find_one({"url_normalized": key}, {"_id": 1})
    if existing:
        return None
    doc = {
        "company": company,
        "url": url,
        "url_normalized": key,
        "status": status,
        "attempts": [],
        "created_at": now,
        "updated_at": now,
        "schema_version": 1,
    }
    return _coll().insert_one(doc).inserted_id


def list_forms(status: Optional[str] = None) -> list[dict[str, Any]]:
    query = {"status": status} if status else {}
    return list(_coll().find(query).sort([("company", 1), ("_id", 1)]))
