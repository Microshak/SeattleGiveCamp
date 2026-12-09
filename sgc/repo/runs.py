"""Repository for the ``runs`` audit log."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from bson import ObjectId

from sgc.db import get_db
from sgc.enums import HEARTBEAT_RUN_KIND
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


def record_heartbeat(
    now: Optional[datetime] = None, params: Optional[dict[str, Any]] = None
) -> ObjectId:
    """Insert one finished ``worker.heartbeat`` row (PRD 56).

    A heartbeat is a *finished* run, not a started one: one insert with
    ``status='ok'``, so a worker that dies never leaves a ``running`` row
    behind.  ``sgc.cli doctor`` reads the newest ``started_at`` of this kind to
    answer "is the worker alive", which is why this is a ``runs`` row and not a
    process check.
    """
    stamp = now or utcnow()
    doc = {
        "kind": HEARTBEAT_RUN_KIND,
        "status": "ok",
        "started_at": stamp,
        "finished_at": stamp,
        "created_at": stamp,
        "updated_at": stamp,
        "schema_version": 1,
        "params": params or {},
        "counts": {},
    }
    return _coll().insert_one(doc).inserted_id


def last_run(kind: str) -> Optional[dict[str, Any]]:
    return _coll().find_one({"kind": kind}, sort=[("started_at", -1)])


def get_run(run_id: str | ObjectId) -> Optional[dict[str, Any]]:
    """One run by id, or ``None`` for a malformed/unknown id (PRD 47)."""
    oid = as_object_id(run_id)
    if not oid:
        return None
    return _coll().find_one({"_id": oid})


def append_step(run_id: str | ObjectId, step: dict[str, Any]) -> bool:
    """Append one browser step and keep ``params.state`` in step with it.

    The steps live under ``params`` because the run validator already allows a
    free-form ``params`` object; no new collection or field is needed.
    """
    oid = as_object_id(run_id)
    if not oid:
        return False
    result = _coll().update_one(
        {"_id": oid},
        {
            "$push": {"params.steps": step},
            "$set": {"params.state": step.get("state", "running"), "updated_at": utcnow()},
        },
    )
    return result.matched_count == 1


def set_params(run_id: str | ObjectId, values: dict[str, Any]) -> bool:
    """Merge *values* into ``params`` without touching ``status`` (PRD 47)."""
    oid = as_object_id(run_id)
    if not oid:
        return False
    update = {f"params.{key}": value for key, value in values.items()}
    update["updated_at"] = utcnow()
    result = _coll().update_one({"_id": oid}, {"$set": update})
    return result.matched_count == 1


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


def list_for_channel(channel_id: str, limit: Optional[int] = None) -> list[dict[str, Any]]:
    """Runs whose ``params.channel_id`` names one channel (PRD 48's history)."""
    query = {"params.channel_id": channel_id}
    cursor = _coll().find(query).sort([("started_at", -1), ("_id", 1)])
    if limit:
        cursor = cursor.limit(int(limit))
    return list(cursor)
