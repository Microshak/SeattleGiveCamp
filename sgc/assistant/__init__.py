"""The assistant behind the floating Ask button (PRD 54).

The package is deliberately small and side-effect free at import time: it opens
no database connection and no network connection.  The four modules are the
plan vocabulary (:mod:`ops`), the allowlist and the no-send rule
(:mod:`guards`), the sentence-to-plan translation (:mod:`planner`) and the
executor that replays a plan through the console's own HTTP routes
(:mod:`executor`).

Nothing here sends mail, submits a form or posts to a channel.  There is no op
for any of those, which is the point.
"""

from __future__ import annotations

__all__ = ["executor", "guards", "ops", "planner"]
