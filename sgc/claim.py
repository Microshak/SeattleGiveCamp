"""The deterministic claim lock for the campaign worker (PRD 46).

The pipeline already exists in script form: ``GMailer/send_org_emails.py``
claims a recipient by inserting a unique ``event_key`` into ``outreach`` and
only sends when that insert wins.  This module is the same mechanism, reduced to
the two functions the new worker needs.  There is no queue broker and no lock
collection — the unique index on ``outreach.event_key`` *is* the lock.

The key is deterministic: ``campaign.slug:member_kind:member_id``, SHA-1 hashed
to a stable 40-character hex string.  Two workers racing on one recipient build
the same key; the first insert wins and the other gets ``DuplicateKeyError``,
which :func:`claim` reports as ``None``.  A retry after a crash finds the same
row and also gets ``None``, so a claimed recipient can never be sent twice.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Mapping, Optional

from pymongo.errors import DuplicateKeyError

#: The length the hashed key is guaranteed to have (SHA-1 hex digest).
CLAIM_KEY_LENGTH = 40


def claim_key(campaign_slug: str, kind: str, identifier: Any) -> str:
    """The stable 40-character claim key for one campaign member.

    ``claim_key("canary-2026", "person", "p0001")`` is the same string in every
    process, on every restart, so a retry cannot choose a different key.
    """
    raw = f"{str(campaign_slug or '').strip()}:{str(kind or '').strip()}:{identifier}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def claim(
    db: Any,
    key: str,
    payload: Mapping[str, Any],
    *,
    now: Optional[datetime] = None,
) -> Optional[Any]:
    """Insert the queued claim; return its id, or ``None`` when already claimed.

    *payload* must already carry the fields the ``outreach`` validator requires
    (``campaign_slug``, ``channel``, ``status`` and the recipient); the worker
    builds them.  The ``event_key`` is written from *key*, never from the
    payload, so the caller cannot accidentally claim under a different key.
    """
    from sgc.db import get_db

    database = db if db is not None else get_db()
    stamp = now or datetime.now(timezone.utc)
    document = {k: v for k, v in payload.items() if k not in ("_id", "event_key")}
    document["event_key"] = str(key)
    document["created_at"] = stamp
    document["updated_at"] = stamp
    document.setdefault("schema_version", 1)
    try:
        return database["outreach"].insert_one(document).inserted_id
    except DuplicateKeyError:
        return None


def is_claimed(db: Any, key: str) -> bool:
    """True when the key already has an ``outreach`` row."""
    from sgc.db import get_db

    database = db if db is not None else get_db()
    return database["outreach"].find_one({"event_key": str(key)}, {"_id": 1}) is not None


__all__ = ["CLAIM_KEY_LENGTH", "claim", "claim_key", "is_claimed"]
