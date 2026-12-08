"""Application settings for the local console.

These are the web-server settings only.  The MongoDB URI stays with
:mod:`sgc.config`; nothing here opens a connection.  Environment overrides are
``SGC_HOST``, ``SGC_PORT`` and ``SGC_DB``, with local defaults suitable for a
fresh checkout.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

APP_DIR = Path(__file__).resolve().parent

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8100
DEFAULT_DB_NAME = "sgc"


@dataclass(frozen=True)
class Settings:
    """Resolved settings for one console process."""

    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    db_name: str = DEFAULT_DB_NAME
    templates_dir: Path = APP_DIR / "templates"
    static_dir: Path = APP_DIR / "static"

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "Settings":
        """Build settings from ``SGC_*`` variables, falling back to defaults."""
        values = os.environ if env is None else env
        host = (values.get("SGC_HOST") or DEFAULT_HOST).strip()
        db_name = (values.get("SGC_DB") or DEFAULT_DB_NAME).strip()
        raw_port = (values.get("SGC_PORT") or str(DEFAULT_PORT)).strip()
        try:
            port = int(raw_port)
        except ValueError:
            raise ValueError(
                f"SGC_PORT must be an integer, got {raw_port!r}"
            ) from None
        if not 1 <= port <= 65535:
            raise ValueError(f"SGC_PORT must be 1-65535, got {port}")
        if not host:
            raise ValueError("SGC_HOST must not be empty")
        if not db_name:
            raise ValueError("SGC_DB must not be empty")
        return cls(host=host, port=port, db_name=db_name)


def load_settings(env: Optional[Mapping[str, str]] = None) -> Settings:
    """Return the process settings (env first, local defaults second)."""
    return Settings.from_env(env)
