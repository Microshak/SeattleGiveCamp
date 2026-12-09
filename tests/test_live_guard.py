"""The destructive live-database fixtures must be opt-in and sgc_test-only."""

from __future__ import annotations

from tests.conftest import (
    LOCAL_DB_HOSTS,
    PRODUCTION_DB_NAME,
    REMOTE_OPT_IN,
    TEST_DB_NAME,
    live_database_decision,
    remote_tests_opted_in,
    safe_test_database,
)

REMOTE_HOST = "seattlegivecamp.example.mongodb.net"


def test_live_database_guard_policy(monkeypatch):
    # Remote cluster, no opt-in: skip.  Remote cluster, explicit opt-in: run.
    assert live_database_decision(REMOTE_HOST, False, "") == "skip"
    assert live_database_decision(REMOTE_HOST, True, "") == "run"
    # The opt-in reads one specific environment variable.
    monkeypatch.delenv(REMOTE_OPT_IN, raising=False)
    assert remote_tests_opted_in() is False
    monkeypatch.setenv(REMOTE_OPT_IN, "1")
    assert remote_tests_opted_in() is True
    # Localhost always runs; production is refused even with the opt-in.
    assert live_database_decision("127.0.0.1", False, "") == "run"
    assert live_database_decision("localhost", False, PRODUCTION_DB_NAME) == "run"
    assert live_database_decision(
        REMOTE_HOST, True, PRODUCTION_DB_NAME
    ) == "refuse"
    assert "127.0.0.1" in LOCAL_DB_HOSTS
    # Nothing but sgc_test may be dropped or recreated.
    assert safe_test_database(TEST_DB_NAME) is True
    assert safe_test_database(PRODUCTION_DB_NAME) is False
    assert safe_test_database("sgc_staging") is False
