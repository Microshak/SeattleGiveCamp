"""Repository for the ``runs`` audit log."""

from __future__ import annotations

from typing import Any, Optional

from bson import ObjectId

from sgc.db import get_db
from sgc.repo._util import as_object_id, utcnow


def _coll():
    return get_db()["runs"]


def start_run(kind: str, params: Optional[dict[str, Any]] = None) -> ObjectId:
    now = utcnow()
    doc = {
        "kind": kind,
        "status": "running",
        "started_at": now,
        "created_at": now,
        "updated_at": now,
        "schema_version": 1,
        "params": params or {},
    }
    return _coll().insert_one(doc).inserted_id


def finish_run(
    run_id: str | ObjectId,
    status: str,
    counts: Optional[dict[str, Any]] = None,
    error: Optional[str] = None,
) -> bool:
    oid = as_object_id(run_id)
    if not oid:
        return False
    values: dict[str, Any] = {
        "status": status,
        "finished_at": utcnow(),
        "updated_at": utcnow(),
    }
    if counts is not None:
        values["counts"] = counts
    if error is not None:
        values["error"] = error
    result = _coll().update_one({"_id": oid}, {"$set": values})
    return result.matched_count == 1


def last_run(kind: str) -> Optional[dict[str, Any]]:
    return _coll().find_one({"kind": kind}, sort=[("started_at", -1)])


def list_runs(kind: Optional[str] = None, limit: Optional[int] = None) -> list[dict[str, Any]]:
    query = {"kind": kind} if kind else {}
    cursor = _coll().find(query).sort([("started_at", -1), ("_id", 1)])
    if limit:
        cursor = cursor.limit(int(limit))
    return list(cursor)


def list_for_slug(kind: str, slug: str, limit: Optional[int] = None) -> list[dict[str, Any]]:
    """Runs whose ``params.slug`` names one campaign (PRD 46's queue tab)."""
    query = {"kind": kind, "params.slug": slug}
    cursor = _coll().find(query).sort([("started_at", -1), ("_id", 1)])
    if limit:
        cursor = cursor.limit(int(limit))
    return list(cursor)
