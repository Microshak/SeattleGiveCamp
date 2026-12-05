"""The single MongoDB client used by the whole repository.

No other module may construct a ``MongoClient``.  The client is created lazily
and cached; :func:`reset_client` exists for tests and CLI lifecycle management.
"""

from __future__ import annotations

import logging
from threading import Lock
from typing import Any, Optional

from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

from sgc.config import Settings, load_settings, redact

logger = logging.getLogger("sgc")

_LOCK = Lock()
_client: Optional[MongoClient] = None
_client_uri: Optional[str] = None

DEFAULT_OPTIONS: dict[str, Any] = {
    "serverSelectionTimeoutMS": 10000,
    "connectTimeoutMS": 10000,
    "retryWrites": True,
    "tz_aware": True,
    "appname": "sgc",
}


def get_client(**overrides: Any) -> MongoClient:
    """Return the process-wide client, creating it on first use.

    ``uri`` may be passed as an override (used by tests); every other keyword is
    forwarded to :class:`pymongo.MongoClient`.
    """
    global _client, _client_uri
    uri = overrides.pop("uri", None)
    with _LOCK:
        if uri is not None and _client is not None and uri != _client_uri:
            _client.close()
            _client = None
        if _client is None:
            settings = load_settings()
            options = dict(DEFAULT_OPTIONS)
            options.update(overrides)
            _client_uri = uri or settings.mongodb_uri
            _client = MongoClient(_client_uri, **options)
            logger.debug("created MongoClient for %s", redact(_client_uri))
    return _client


def get_settings() -> Settings:
    """Convenience wrapper so callers do not import config directly."""
    return load_settings()


def get_db(name: Optional[str] = None) -> Database:
    """Return the configured database (``sgc`` by default)."""
    settings = load_settings()
    return get_client()[name or settings.db_name]


def ping(verbose: bool = False) -> dict[str, Any]:
    """Test connectivity and schema presence.  Never raises.

    Returns ``{"ok", "version", "db", "collections", "error"}``.  The error text
    is the driver's message only (it never contains the URI or password).
    """
    result: dict[str, Any] = {
        "ok": False,
        "version": "",
        "db": "",
        "collections": 0,
        "backend": "mongo",
        "error": None,
    }
    try:
        settings = load_settings()
        result["db"] = settings.db_name
        result["backend"] = settings.backend
        client = get_client()
        info = client.admin.command("buildInfo")
        result["version"] = str(info.get("version", ""))
        names = get_db().list_collection_names()
        result["collections"] = len(names)
        result["ok"] = True
    except PyMongoError as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    except Exception as exc:  # configuration problems are reported, not raised
        result["error"] = f"{type(exc).__name__}: {exc}"
    return result


def reset_client() -> None:
    """Close and forget the cached client (tests)."""
    global _client, _client_uri
    with _LOCK:
        if _client is not None:
            try:
                _client.close()
            finally:
                _client = None
                _client_uri = None
