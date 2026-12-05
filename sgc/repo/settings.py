"""Repository for the ``settings`` singleton collection."""

from __future__ import annotations

from typing import Any

from sgc.db import get_db
from sgc.repo._util import utcnow


def _coll():
    return get_db()["settings"]


def get_setting(key: str, default: Any = None) -> Any:
    doc = _coll().find_one({"_id": key})
    return doc.get("value") if doc is not None else default


def set_setting(key: str, value: Any) -> None:
    now = utcnow()
    _coll().update_one(
        {"_id": key},
        {
            "$set": {"value": value, "updated_at": now},
            "$setOnInsert": {"created_at": now, "schema_version": 1},
        },
        upsert=True,
    )
