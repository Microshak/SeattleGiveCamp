"""Tests for config precedence, redaction and backend parsing."""

from __future__ import annotations

import pytest

from sgc.config import ConfigError, Settings, load_settings, redact

URI_KEYS = ("SGC_MONGODB_URI", "MONGODB_URI", "mongodb")


@pytest.fixture(autouse=True)
def _clear_uri_env(monkeypatch):
    for key in URI_KEYS + ("SGC_DB_NAME", "SGC_DATA_BACKEND"):
        monkeypatch.delenv(key, raising=False)
    try:
        yield
    finally:
        # ``load_dotenv`` writes into os.environ directly, so monkeypatch cannot
        # undo values injected from a temporary .env file.
        import os

        for key in URI_KEYS + ("SGC_DB_NAME", "SGC_DATA_BACKEND"):
            os.environ.pop(key, None)


def test_redact_removes_password_and_query():
    uri = "mongodb+srv://alice:s3cr3t@cluster.example.net/sgc?retryWrites=true"
    redacted = redact(uri)
    assert "s3cr3t" not in redacted
    assert "retryWrites" not in redacted
    assert "alice" in redacted
    assert "cluster.example.net" in redacted


def test_redact_handles_at_in_password():
    uri = "mongodb+srv://alice:p@ss@cluster.example.net/db"
    redacted = redact(uri)
    assert "p@ss" not in redacted
    assert redacted.startswith("mongodb+srv://alice:***@")


def test_redact_empty():
    assert redact("") == ""


def test_repr_hides_secret():
    settings = Settings(
        mongodb_uri="mongodb://u:topsecret@h/",
        db_name="sgc",
        backend="mongo",
        env_file=None,
        source_key="test",
    )
    assert "topsecret" not in repr(settings)


def test_precedence_explicit_argument(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("mongodb=mongodb://file:pass@filehost/db\n")
    monkeypatch.setenv("MONGODB_URI", "mongodb://env:pass@envhost/db")
    settings = load_settings(env_file=env, mongodb_uri="mongodb://argument:pass@arghost/db")
    assert "arghost" in settings.mongodb_uri
    assert settings.source_key == "argument"


def test_precedence_env_over_file(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("mongodb=mongodb://file:pass@filehost/db\n")
    monkeypatch.setenv("SGC_MONGODB_URI", "mongodb://env:pass@envhost/db")
    settings = load_settings(env_file=env)
    assert "envhost" in settings.mongodb_uri
    assert settings.source_key == "SGC_MONGODB_URI"


def test_legacy_key_fallback(tmp_path):
    env = tmp_path / ".env"
    env.write_text("mongodb=mongodb://legacy:pass@legacyhost/db\n")
    settings = load_settings(env_file=env)
    assert "legacyhost" in settings.mongodb_uri
    assert settings.source_key == "mongodb"


def test_missing_uri_raises(tmp_path):
    env = tmp_path / ".env"
    env.write_text("SGC_DB_NAME=sgc\n")
    with pytest.raises(ConfigError):
        load_settings(env_file=env)


def test_missing_explicit_env_file_raises(tmp_path):
    with pytest.raises(ConfigError):
        load_settings(env_file=tmp_path / "nope.env")


def test_backend_parsing(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("mongodb=mongodb://u:p@h/db\n")
    monkeypatch.setenv("SGC_DATA_BACKEND", "dual")
    settings = load_settings(env_file=env)
    assert settings.backend == "dual"
    assert settings.is_mongo()
    assert settings.is_dual()
    assert not settings.is_sheets()


def test_invalid_backend_raises(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("mongodb=mongodb://u:p@h/db\n")
    monkeypatch.setenv("SGC_DATA_BACKEND", "sqlite")
    with pytest.raises(ConfigError):
        load_settings(env_file=env)
