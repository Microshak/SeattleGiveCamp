"""Schema invariants plus live idempotency/validator tests."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pymongo.errors import DuplicateKeyError, WriteError

from sgc.db import get_client
from sgc.schema import COLLECTIONS, apply, check, drop_all


def test_eleven_collections_and_stable_index_names():
    assert set(COLLECTIONS) == {
        "campaigns",
        "organizations",
        "people",
        "outreach",
        "suppressions",
        "channels",
        "forms",
        "grants",
        "sponsorship_agreements",
        "runs",
        "settings",
    }
    for spec in COLLECTIONS.values():
        names = [index.name for index in spec.indexes]
        assert len(names) == len(set(names)), spec.name
        assert all(name.startswith("ix_") for name in names), spec.name
        assert spec.validator["$jsonSchema"]["required"], spec.name


def test_apply_twice_is_idempotent(test_db):
    second = apply(test_db)
    assert second.created == []
    assert second.updated == []
    assert second.indexes == []
    assert second.ok, second.problems


def test_check_ok(test_db):
    report = check(test_db)
    assert report.ok, report.problems
    assert len(report.collections) == 11


def test_unique_organization_key(test_db):
    now = datetime.now(timezone.utc)
    doc = {
        "kind": "venue",
        "name": "The Hall",
        "name_normalized": "the hall",
        "dedupe_key": "venue|the hall|seattle",
        "created_at": now,
        "updated_at": now,
        "schema_version": 1,
    }
    test_db["organizations"].insert_one(dict(doc))
    with pytest.raises(DuplicateKeyError):
        test_db["organizations"].insert_one(dict(doc))


def test_strict_validator_rejects_bogus_status(test_db):
    apply(test_db, strict=True)
    now = datetime.now(timezone.utc)
    doc = {
        "channel_id": "bogus",
        "campaign_slug": "volunteer-channels-2026",
        "name": "Bogus",
        "platform": "reddit",
        "status": "bogus",
        "priority": 1,
        "created_at": now,
        "updated_at": now,
        "schema_version": 1,
    }
    with pytest.raises(WriteError):
        test_db["channels"].insert_one(doc)


def test_drop_all_guard():
    guard_db = get_client()["sgc_guard_check"]
    with pytest.raises(PermissionError):
        drop_all(guard_db)
