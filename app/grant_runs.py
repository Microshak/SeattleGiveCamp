"""Background fill runs for the grants calendar (PRD 50).

The same job/step model as ``app.channel_runs`` (PRD 47): ``start`` writes the
``runs`` row, reserves the grant for this process and returns the run id before
the daemon thread has touched Chrome.  The thread appends each step to that one
row, so a page reload or a second tab reads the same ordered log.

The driver stops at a screenshot; nothing here clicks anything.  A run that ends
``ready`` sets the grant's status to ``ready`` (the form is filled and waiting
for a person); a run that fails puts the status back to where it started.
"""

from __future__ import annotations

import threading
from typing import Any, Mapping, Optional

from sgc import browser as browser_lib
from sgc.channels.base import TERMINAL_STATES, Step
from sgc.facts import FactsError, load_facts
from sgc.grants import fill as fill_lib

#: Grants this process is filling right now.  The database is the UI's source
#: of truth; this set only closes the double-click race in one process.
_ACTIVE: set[str] = set()
_LOCK = threading.Lock()


def active_slugs() -> set[str]:
    """A snapshot of the in-process reservations (tests and diagnostics)."""
    with _LOCK:
        return set(_ACTIVE)


def _emit(store: Any, run_id: str, step: Step) -> None:
    """Append one step; a store hiccup must not leave a half-written thread."""
    try:
        store.append_step(run_id, step)
    except Exception:
        pass


def _finish(store: Any, run_id: str, state: str, screenshot: str, steps: int) -> None:
    try:
        store.finish_run(run_id, state, screenshot, steps)
    except Exception:
        pass


def _execute(store: Any, grant: Mapping[str, Any], run_id: str) -> None:
    steps = 0
    screenshot = ""
    session: Optional[Any] = None
    slug = str(grant.get("slug") or "")
    try:
        facts = load_facts()
        profile = store.profile()
        answers = fill_lib.answers_from(profile, facts, store.ledger())
        documents = profile.get("documents") or []
        session = browser_lib.connect()
        last = Step("running", "starting")
        for step in fill_lib.run_fill(
            fill_lib.DEFAULT_DRIVER, session, grant, answers, documents
        ):
            _emit(store, run_id, step)
            steps += 1
            last = step
            if step.screenshot:
                screenshot = step.screenshot
        final = last.state if last.state in TERMINAL_STATES else "failed"
        _finish(store, run_id, final, screenshot, steps)
    except browser_lib.BrowserUnavailable as exc:
        _emit(store, run_id, Step("failed", str(exc)))
        _finish(store, run_id, "failed", "", steps + 1)
    except FactsError as exc:
        _emit(
            store,
            run_id,
            Step(
                "failed",
                f"facts.yaml could not be read, so nothing was filled: {exc}",
            ),
        )
        _finish(store, run_id, "failed", "", steps + 1)
    except Exception as exc:
        _emit(
            store,
            run_id,
            Step("failed", f"The grant form driver stopped: {exc}"),
        )
        _finish(store, run_id, "failed", screenshot, steps + 1)
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:
                pass
        with _LOCK:
            _ACTIVE.discard(slug)


def start(store: Any, grant: Mapping[str, Any]) -> Optional[str]:
    """Start one fill in a daemon thread; ``None`` when the grant is busy."""
    slug = str(grant.get("slug") or "")
    with _LOCK:
        if slug in _ACTIVE:
            return None
        _ACTIVE.add(slug)
    try:
        run_id = store.begin_run(grant)
    except Exception:
        with _LOCK:
            _ACTIVE.discard(slug)
        raise
    thread = threading.Thread(
        target=_execute,
        args=(store, dict(grant), run_id),
        daemon=True,
        name=f"grant-fill-{slug or 'grant'}",
    )
    thread.start()
    return run_id
