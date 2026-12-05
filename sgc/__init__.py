"""Seattle GiveCamp data layer.

One package owns the MongoDB connection, configuration, schema and repositories so
that every script in the repo uses the same definitions.  Importing this package
does not open a connection; call :func:`get_db` when you need one.

    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from sgc.db import get_db

"""

from __future__ import annotations

__version__ = "0.1.0"

from sgc.db import get_client, get_db  # noqa: E402

__all__ = ["__version__", "get_client", "get_db"]
