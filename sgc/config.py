"""Configuration resolution for the ``sgc`` package.

The repository-root ``.env`` is loaded without overriding real environment
variables.  The MongoDB URI is resolved in this order:

1. an explicit argument passed to :func:`load_settings`
2. ``SGC_MONGODB_URI``
3. ``MONGODB_URI``
4. ``mongodb`` (the legacy key already used by the repo)

The URI is never printed raw: :func:`redact` removes the password and query
string, and :class:`Settings.__repr__` uses it.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import quote_plus, urlsplit, urlunsplit

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENV_FILE = REPO_ROOT / ".env"

BACKENDS = ("mongo", "sheets", "dual")
DEFAULT_DB_NAME = "sgc"

#: Order matters: the first key present wins.
URI_KEYS = ("SGC_MONGODB_URI", "MONGODB_URI", "mongodb")


class ConfigError(RuntimeError):
    """Raised when the configuration cannot be resolved."""


@dataclass(frozen=True)
class Settings:
    """Resolved settings for one process."""

    mongodb_uri: str
    db_name: str
    backend: str
    env_file: Optional[Path]
    source_key: str

    def is_mongo(self) -> bool:
        """True when Mongo should be written (``mongo`` or ``dual``)."""
        return self.backend in ("mongo", "dual")

    def is_dual(self) -> bool:
        """True when both Mongo and the legacy Sheets path should be written."""
        return self.backend == "dual"

    def is_sheets(self) -> bool:
        """True when the legacy Sheets path is authoritative."""
        return self.backend == "sheets"

    def __repr__(self) -> str:  # pragma: no cover - exercised in test_config
        return (
            f"Settings(mongodb_uri={redact(self.mongodb_uri)!r}, db_name={self.db_name!r}, "
            f"backend={self.backend!r}, env_file={str(self.env_file)!r}, "
            f"source_key={self.source_key!r})"
        )


def _redact_mongodb_uri(uri: str) -> str:
    """Replace the password and the query string with ``***``.

    Handles both plain and SRV URIs, passwords containing ``@`` (by splitting on
    the last ``@`` of the authority) and percent-encoded credentials.
    """
    if not uri:
        return ""
    try:
        scheme, _, rest = uri.partition("://")
        if not rest:
            return "***"
        authority, sep, path = rest.partition("/")
        host = authority.rsplit("@", 1)[1] if "@" in authority else authority
        user = ""
        if "@" in authority:
            userinfo = authority.rsplit("@", 1)[0]
            user = userinfo.split(":", 1)[0]
        netloc = f"{user}:***@{host}" if user else host
        query = "***" if "?" in path else ""
        base = f"{scheme}://{netloc}"
        clean_path = path.split("?", 1)[0]
        if clean_path:
            base += "/" + clean_path
        if query:
            base += "?" + query
        return base
    except Exception:  # nothing about a malformed URI is safe to echo
        return "***"


def redact(uri: str) -> str:
    """Public alias used by every log line that mentions a URI."""
    return _redact_mongodb_uri(uri)


def _coerce_backend(value: str) -> str:
    backend = (value or "").strip().lower() or "mongo"
    if backend not in BACKENDS:
        raise ConfigError(
            f"SGC_DATA_BACKEND must be one of {', '.join(BACKENDS)}; got {value!r}"
        )
    return backend


def load_settings(
    env_file: Optional[Path | str] = None,
    *,
    mongodb_uri: Optional[str] = None,
    db_name: Optional[str] = None,
    backend: Optional[str] = None,
) -> Settings:
    """Load settings from the environment and the repository ``.env``.

    ``load_dotenv(..., override=False)`` guarantees that a real environment
    variable always wins over a value in the file.
    """
    explicit = Path(env_file) if env_file is not None else DEFAULT_ENV_FILE
    path: Optional[Path]
    if explicit.exists():
        load_dotenv(dotenv_path=explicit, override=False)
        path = explicit.resolve()
    elif env_file is not None:
        raise ConfigError(f"env file not found: {explicit}")
    else:
        path = None

    uri = mongodb_uri
    source_key = "argument"
    if not uri:
        for key in URI_KEYS:
            value = os.environ.get(key, "").strip()
            if value:
                uri = value
                source_key = key
                break
    if not uri:
        raise ConfigError(
            "no MongoDB URI found: set SGC_MONGODB_URI (or MONGODB_URI / mongodb) "
            f"in {DEFAULT_ENV_FILE} or the environment"
        )

    resolved_db = (db_name or os.environ.get("SGC_DB_NAME", "") or DEFAULT_DB_NAME).strip()
    if not resolved_db:
        raise ConfigError("SGC_DB_NAME must not be empty")
    resolved_backend = _coerce_backend(
        backend if backend is not None else os.environ.get("SGC_DATA_BACKEND", "mongo")
    )
    return Settings(
        mongodb_uri=uri.strip(),
        db_name=resolved_db,
        backend=resolved_backend,
        env_file=path,
        source_key=source_key,
    )


def quote_credentials(username: str, password: str) -> str:
    """Helper for building a URI from raw credentials (tests/tooling only)."""
    return f"{quote_plus(username)}:{quote_plus(password)}"


def uri_with_credentials(uri: str, username: str, password: str) -> str:
    """Return *uri* with its userinfo replaced by RFC-3986 encoded credentials."""
    parts = urlsplit(uri)
    host = parts.hostname or ""
    port = f":{parts.port}" if parts.port else ""
    netloc = f"{quote_credentials(username, password)}@{host}{port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
