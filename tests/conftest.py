"""Shared pytest fixtures.

Repository tests use a live Atlas connection against ``sgc_test`` and are
skipped (not failed) when credentials are unavailable.  They never touch the
production ``sgc`` database.
"""

from __future__ import annotations

import pytest

from sgc.db import get_db, ping, reset_client
from sgc.schema import apply, drop_all


@pytest.fixture(scope="session")
def live_available():
    reset_client()
    result = ping()
    if not result["ok"]:
        pytest.skip(f"MongoDB unavailable: {result['error']}")
    return True


@pytest.fixture()
def test_db(monkeypatch, live_available):
    monkeypatch.setenv("SGC_DB_NAME", "sgc_test")
    reset_client()
    db = get_db()
    drop_all(db)
    apply(db, validators=True, strict=False)
    try:
        yield db
    finally:
        drop_all(db)
        reset_client()
