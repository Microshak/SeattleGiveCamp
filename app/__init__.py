"""Seattle GiveCamp operations console.

Local-only FastAPI application: one user, no auth, bound to ``127.0.0.1``.
Importing this package does not touch MongoDB; screens own their data access.
"""

from __future__ import annotations
