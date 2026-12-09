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


def events_for_campaigns(
    campaign_slugs: Iterable[str],
    *,
    statuses: Iterable[str] = ("sent", "delivered", "replied"),
    channel: str = "email",
) -> list[dict[str, Any]]:
    """Email events for a set of campaigns — PRD 44's "already contacted" join.

    The store passes the other campaigns in the same season; this helper only
    narrows to sends and projects the fields the breakdown reads.
    """
    slugs = [slug for slug in campaign_slugs if slug]
    if not slugs:
        return []
    query: dict[str, Any] = {
        "campaign_slug": {"$in": slugs},
        "status": {"$in": [status for status in statuses if status]},
    }
    if channel:
        query["channel"] = channel
    return list(
        _coll()
        .find(
            query,
            {
                "event_key": 1,
                "campaign_slug": 1,
                "channel": 1,
                "status": 1,
                "at": 1,
                "recipient.email_normalized": 1,
            },
        )
        .sort([("at", -1), ("_id", 1)])
    )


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


# ---------------------------------------------------------------------------
# PRD 26 helper: pending recipients for a campaign (the only selection path)
# ---------------------------------------------------------------------------


def pending_recipients(
    campaign_slug: str, *, limit: Optional[int] = None, filter_mode: Optional[str] = None
) -> list[dict[str, Any]]:
    """Resolve a campaign audience to sendable recipients.

    Order is exactly the PRD 26 contract: audience → valid emails →
    do_not_contact → already contacted/suppressed → dedupe by normalized email →
    stop-word filter → sort by name → limit.  ``failed/ambiguous-claim``
    addresses are also excluded so a crashed run is never retried automatically.
    """
    from sgc.repo import campaigns as campaigns_repo
    from sgc.repo import organizations as orgs_repo
    from sgc.repo import people as people_repo
    from sgc.repo import settings as settings_repo

    campaign = campaigns_repo.get_campaign(campaign_slug)
    if not campaign:
        return []
    audience = campaign.get("audience") or {}
    filter_spec = audience.get("filter") or {}
    required_tags = filter_spec.get("tags") or []
    recipients: list[dict[str, Any]] = []

    for kind in audience.get("kinds") or []:
        for org in orgs_repo.find_orgs(kind=kind, has_email=True, tags=required_tags or None):
            if org.get("do_not_contact"):
                continue
            for item in org.get("emails", []):
                address = item.get("address") or item.get("address_normalized", "")
                normalized = item.get("address_normalized") or normalize_email(address)
                if not normalized or item.get("status") in ("invalid", "bounced"):
                    continue
                legacy_rows = [
                    entry.get("row")
                    for entry in org.get("legacy", [])
                    if isinstance(entry.get("row"), int)
                ]
                recipients.append(
                    {
                        "name": org.get("name", ""),
                        "email": address or normalized,
                        "email_normalized": normalized,
                        "org_id": org.get("_id"),
                        "person_id": None,
                        "org_kind": org.get("kind", kind),
                        "legacy_row": min(legacy_rows) if legacy_rows else 0,
                    }
                )

    for role in audience.get("roles") or []:
        for person in people_repo.find_people(roles=[role]):
            if person.get("do_not_contact"):
                continue
            name = (person.get("name") or {}).get("full", "")
            for item in person.get("emails", []):
                address = item.get("address") or item.get("address_normalized", "")
                normalized = item.get("address_normalized") or normalize_email(address)
                if not normalized or item.get("status") in ("invalid", "bounced"):
                    continue
                legacy_rows = [
                    entry.get("row")
                    for entry in person.get("legacy", [])
                    if isinstance(entry.get("row"), int)
                ]
                recipients.append(
                    {
                        "name": name,
                        "email": address or normalized,
                        "email_normalized": normalized,
                        "org_id": None,
                        "person_id": person.get("_id"),
                        "org_kind": "person",
                        "legacy_row": min(legacy_rows) if legacy_rows else 0,
                    }
                )

    contacted = contacted_emails(campaign_slug)
    blocked = {
        doc.get("recipient", {}).get("email_normalized")
        for doc in _coll().find(
            {
                "campaign_slug": campaign_slug,
                "channel": "email",
                "status": "failed",
                "meta.reason": "ambiguous-claim",
            },
            {"recipient.email_normalized": 1},
        )
    }
    stop_words: list[str] = []
    email_defaults = campaign.get("email_defaults") or {}
    effective_filter = str(
        filter_mode if filter_mode is not None else email_defaults.get("filter_mode", "TRUE")
    ).upper()
    if effective_filter != "FALSE":
        filters = settings_repo.get_setting("filters", {}) or {}
        stop_words = list(filters.get("stop_words") or [])

    # Dedupe by email BEFORE the stop-word filter, keeping the row the legacy
    # sheet path would have kept (lowest manifest/row order).
    by_email: dict[str, dict[str, Any]] = {}
    for recipient in recipients:
        normalized = recipient.get("email_normalized")
        if not normalized:
            continue
        current = by_email.get(normalized)
        if current is None or recipient.get("legacy_row", 0) < current.get("legacy_row", 0):
            by_email[normalized] = recipient

    selected: list[dict[str, Any]] = []
    for recipient in sorted(by_email.values(), key=lambda item: (item["name"].lower(), item.get("legacy_row", 0))):
        normalized = recipient["email_normalized"]
        if normalized in contacted or normalized in blocked:
            continue
        if stop_words and any(word in recipient["name"].lower() for word in stop_words):
            continue
        selected.append(recipient)
        if limit and len(selected) >= limit:
            break
    return selected


# ---------------------------------------------------------------------------
# Reference lookups for the roster delete screen (PRD 42)
# ---------------------------------------------------------------------------


def _reference_query(
    person_id: Optional[Any] = None, emails: Optional[Iterable[str]] = None
) -> dict[str, Any]:
    clauses: list[dict[str, Any]] = []
    oid = as_object_id(person_id) if person_id is not None else None
    if oid is not None:
        clauses.append({"person_id": oid})
    normalized = [email for email in (emails or []) if email]
    if normalized:
        clauses.append({"recipient.email_normalized": {"$in": normalized}})
    if not clauses:
        return {"_id": None}
    if len(clauses) == 1:
        return clauses[0]
    return {"$or": clauses}


def references_for_person(
    person_id: Any, emails: Optional[Iterable[str]] = None, *, limit: int = 20
) -> tuple[int, list[dict[str, Any]]]:
    """Count and list the ledger rows that mention one person by id or email."""
    query = _reference_query(person_id, emails)
    total = _coll().count_documents(query)
    rows = list(
        _coll()
        .find(
            query,
            {
                "campaign_slug": 1,
                "channel": 1,
                "status": 1,
                "at": 1,
                "created_at": 1,
                "recipient": 1,
            },
        )
        .sort([("at", -1), ("created_at", -1)])
        .limit(max(1, int(limit)))
    )
    return total, rows


def references_for_emails(
    emails: Optional[Iterable[str]], *, limit: int = 20
) -> tuple[int, list[dict[str, Any]]]:
    """Count and list the ledger rows addressed to any of *emails*."""
    normalized = [email for email in (emails or []) if email]
    if not normalized:
        return 0, []
    query = {"recipient.email_normalized": {"$in": normalized}}
    total = _coll().count_documents(query)
    rows = list(
        _coll()
        .find(
            query,
            {
                "campaign_slug": 1,
                "channel": 1,
                "status": 1,
                "at": 1,
                "created_at": 1,
                "recipient": 1,
            },
        )
        .sort([("at", -1), ("created_at", -1)])
        .limit(max(1, int(limit)))
    )
    return total, rows


def count_for_campaigns(slugs: Iterable[str]) -> int:
    """Count every ledger row belonging to the given campaigns."""
    keys = [slug for slug in slugs if slug]
    if not keys:
        return 0
    return _coll().count_documents({"campaign_slug": {"$in": keys}})


def counts_for_campaigns(
    slugs: Iterable[str], *, statuses: Optional[Iterable[str]] = None
) -> dict[str, int]:
    """Count ledger rows per status for the given campaigns (PRD 43 cards)."""
    keys = [slug for slug in slugs if slug]
    if not keys:
        return {}
    match: dict[str, Any] = {"campaign_slug": {"$in": keys}}
    if statuses:
        match["status"] = {"$in": [status for status in statuses if status]}
    rows = _coll().aggregate(
        [{"$match": match}, {"$group": {"_id": "$status", "n": {"$sum": 1}}}]
    )
    return {
        str(row["_id"]): int(row["n"])
        for row in rows
        if row.get("_id") is not None and row.get("n")
    }


def delete_for_campaign(
    campaign_slug: str, campaign_id: Any = None
) -> int:
    """Delete the ledger rows attributed to one campaign; returns the count.

    A row belongs to the campaign when it names the slug or the campaign's
    ``_id`` — imported rows sometimes carry only one of the two.
    """
    clauses: list[dict[str, Any]] = [{"campaign_slug": campaign_slug}]
    oid = as_object_id(campaign_id) if campaign_id is not None else None
    if oid is not None:
        clauses.append({"campaign_id": oid})
    query = clauses[0] if len(clauses) == 1 else {"$or": clauses}
    return int(_coll().delete_many(query).deleted_count)
