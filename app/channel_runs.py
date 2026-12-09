"""Background browser runs for the listing tiles (PRD 47).

``start`` writes the audit row, reserves the channel for this process, and
returns the run id before the daemon thread has touched Chrome.  The thread
appends each step to the same ``runs`` row the JSON endpoint reads, so a page
reload (or a second tab) sees the same log.

Nothing here writes ``channels.status``.  A run can end ``needs_human`` or
``ready`` with the browser still open; only the person's "Mark posted" does the
status change.
"""

from __future__ import annotations

import threading
from typing import Any, Mapping, Optional

from sgc import browser as browser_lib
from sgc.channels import driver_for
from sgc.channels.base import TERMINAL_STATES, Step, run_sequence
from sgc.facts import FactsError, load_facts

#: Channels this process is running right now.  The database is the source of
#: truth for the UI; this set just closes the double-click race in one process.
_ACTIVE: set[str] = set()
_LOCK = threading.Lock()


def active_channel_ids() -> set[str]:
    """A snapshot of the in-process reservations (tests and diagnostics)."""
    with _LOCK:
        return set(_ACTIVE)


def _manual_message(channel: Mapping[str, Any]) -> str:
    name = str(channel.get("name") or channel.get("channel_id") or "this site")
    target = str(channel.get("target_url") or "").strip()
    where = f"open {target} in Chrome" if target else "open the site in Chrome"
    return f"No automated driver for {name} yet — {where} and do this one by hand."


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


def _execute(store: Any, channel: Mapping[str, Any], run_id: str) -> None:
    steps = 0
    screenshot = ""
    session: Optional[Any] = None
    platform = str(channel.get("platform") or "")
    try:
        driver = driver_for(platform)
        if driver is None:
            step = Step("needs_human", _manual_message(channel))
            _emit(store, run_id, step)
            _finish(store, run_id, "needs_human", step.screenshot, 1)
            return
        facts = load_facts()
        session = browser_lib.connect()
        last = Step("running", "starting")
        for step in run_sequence(driver, session, channel, facts):
            _emit(store, run_id, step)
            steps += 1
            last = step
            if step.screenshot:
                screenshot = step.screenshot
        final = last.state if last.state in TERMINAL_STATES else "failed"
        _finish(store, run_id, final, screenshot, steps)
    except browser_lib.BrowserUnavailable as exc:
        step = Step("failed", str(exc))
        _emit(store, run_id, step)
        _finish(store, run_id, "failed", "", steps + 1)
    except FactsError as exc:
        step = Step("failed", f"facts.yaml could not be read, so nothing was filled: {exc}")
        _emit(store, run_id, step)
        _finish(store, run_id, "failed", "", steps + 1)
    except Exception as exc:
        step = Step("failed", f"The {platform or 'listing'} driver stopped: {exc}")
        _emit(store, run_id, step)
        _finish(store, run_id, "failed", screenshot, steps + 1)
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:
                pass
        with _LOCK:
            _ACTIVE.discard(str(channel.get("channel_id") or ""))


def start(store: Any, channel: Mapping[str, Any]) -> Optional[str]:
    """Start one run in a daemon thread; ``None`` when the channel is busy."""
    channel_id = str(channel.get("channel_id") or "")
    with _LOCK:
        if channel_id in _ACTIVE:
            return None
        _ACTIVE.add(channel_id)
    try:
        run_id = store.begin_run(channel)
    except Exception:
        with _LOCK:
            _ACTIVE.discard(channel_id)
        raise
    thread = threading.Thread(
        target=_execute,
        args=(store, dict(channel), run_id),
        daemon=True,
        name=f"channel-run-{channel_id or 'listing'}",
    )
    thread.start()
    return run_id
