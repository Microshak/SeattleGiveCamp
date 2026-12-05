"""Shared internals for the repositories (not part of the public API)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable, Optional

from bson import ObjectId

from sgc.normalize import normalize_email, normalize_phone


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def as_object_id(value: Any) -> Optional[ObjectId]:
    if isinstance(value, ObjectId):
        return value
    if isinstance(value, str) and ObjectId.is_valid(value):
        return ObjectId(value)
    return None


def envelope(*, created: bool = True) -> dict[str, Any]:
    now = utcnow()
    doc: dict[str, Any] = {
        "updated_at": now,
        "schema_version": 1,
    }
    if created:
        doc["created_at"] = now
    return doc


def legacy_tuple(entry: Any) -> tuple[str, str, int, str]:
    if isinstance(entry, dict):
        return (
            str(entry.get("sheet_id", "")),
            str(entry.get("tab", "")),
            int(entry.get("row", 0) or 0),
            str(entry.get("key", "")),
        )
    raise TypeError(f"legacy entry must be a dict, got {type(entry)!r}")


def merge_legacy(existing: Iterable[Any], incoming: Optional[Iterable[Any]]) -> list[dict[str, Any]]:
    """Append only new ``(sheet_id, tab, row, key)`` provenance tuples."""
    seen: dict[tuple[str, str, int, str], dict[str, Any]] = {}
    for entry in list(existing or []) + list(incoming or []):
        if not isinstance(entry, dict):
            continue
        key = legacy_tuple(entry)
        if key not in seen:
            seen[key] = dict(entry)
    return list(seen.values())


def normalize_email_item(item: Any) -> Optional[dict[str, Any]]:
    """Accept ``"a@b.com"`` or a partial dict and return the stored shape."""
    if isinstance(item, str):
        address = item.strip()
        normalized = normalize_email(address)
        if not normalized:
            return None
        return {
            "address": address,
            "address_normalized": normalized,
            "status": "unverified",
            "source": "import",
        }
    if isinstance(item, dict):
        address = str(item.get("address", "")).strip()
        normalized = normalize_email(address) or str(item.get("address_normalized", "")).strip()
        if not normalized:
            return None
        out = dict(item)
        out["address"] = address or normalized
        out["address_normalized"] = normalized
        out.setdefault("status", "unverified")
        out.setdefault("source", "import")
        return out
    return None


def normalize_phone_item(item: Any) -> Optional[dict[str, Any]]:
    if isinstance(item, str):
        parsed = normalize_phone(item)
        if not parsed["e164"]:
            return None
        return {"e164": parsed["e164"], "raw": parsed["raw"], "status": "new", "source": "manual"}
    if isinstance(item, dict):
        raw = item.get("e164") or item.get("raw") or ""
        parsed = normalize_phone(raw)
        e164 = parsed["e164"] or str(item.get("e164", "")).strip()
        if not e164:
            return None
        out = dict(item)
        out["e164"] = e164
        out.setdefault("raw", parsed["raw"] or raw)
        out.setdefault("status", "new")
        out.setdefault("source", "manual")
        return out
    return None


def merge_emails(
    existing: Iterable[Any], incoming: Optional[Iterable[Any]]
) -> list[dict[str, Any]]:
    """Merge by ``address_normalized``; existing status/source wins."""
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for item in list(existing or []) + list(incoming or []):
        normalized = normalize_email_item(item)
        if not normalized:
            continue
        key = normalized["address_normalized"]
        if key not in merged:
            merged[key] = normalized
            order.append(key)
        else:
            current = merged[key]
            for field, value in normalized.items():
                if field in ("status", "address", "address_normalized"):
                    continue
                if not current.get(field) and value:
                    current[field] = value
    return [merged[key] for key in order]


def merge_phones(
    existing: Iterable[Any], incoming: Optional[Iterable[Any]]
) -> list[dict[str, Any]]:
    """Merge by ``e164``; a human ``verified``/``bad`` verdict is never downgraded."""
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for item in list(existing or []) + list(incoming or []):
        normalized = normalize_phone_item(item)
        if not normalized:
            continue
        key = normalized["e164"]
        if key not in merged:
            merged[key] = normalized
            order.append(key)
        else:
            current = merged[key]
            if current.get("status") not in ("verified", "bad"):
                current["status"] = normalized.get("status", current.get("status", "new"))
            if not current.get("source") and normalized.get("source"):
                current["source"] = normalized["source"]
            for field in ("raw", "label"):
                if not current.get(field) and normalized.get(field):
                    current[field] = normalized[field]
    return [merged[key] for key in order]


def merge_mapping(
    existing: Optional[dict[str, Any]], incoming: Optional[dict[str, Any]]
) -> dict[str, Any]:
    """Shallow merge that never blanks an existing non-empty value.

    ``source`` values are unioned (scrapers may discover the same firm from
    several directories); every other key keeps the existing value unless it is
    empty.
    """
    out = dict(existing or {})
    for key, value in (incoming or {}).items():
        if key == "source":
            out[key] = _union_source(out.get(key), value)
            continue
        current = out.get(key)
        if current in (None, "", [], {}) and value not in (None, "", [], {}):
            out[key] = value
        elif current is None and value is not None:
            out[key] = value
    return out


def _union_source(current: Any, incoming: Any) -> Any:
    def as_list(value: Any) -> list[Any]:
        if value in (None, "", [], {}):
            return []
        return list(value) if isinstance(value, (list, tuple)) else [value]

    values: list[Any] = []
    for value in as_list(current) + as_list(incoming):
        if value not in values:
            values.append(value)
    if not values:
        return current
    return values[0] if len(values) == 1 else values
