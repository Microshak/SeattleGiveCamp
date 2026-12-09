"""The communities screen's store and its tile model (PRD 48).

One tile per community row.  The tile's state is the last browser run first and
the human's ``status`` second, and the device is the same one PRD 47 uses for
the listing tiles: a run can end ``ready`` with a composer filled in and the
tile still says "not posted", because only the person's Mark action writes
``posted``/``rejected``/``skipped``.

``build_tile``/``build_tiles``/``summarize`` are pure functions over channel
documents, so the route tests and the Mongo-backed store agree on every state.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Iterable, Mapping, Optional
from urllib.parse import quote

from app.channel_stores import RUN_OUTCOMES, clock_label, day_label, iso, run_state, step_view
from sgc.communities import (
    ACTION_LABELS,
    FILTERS,
    action_for,
    description,
    is_community,
    manual_steps,
    mark_error,
    messaging_disabled,
    organizer_email,
    platform_label,
    platforms_for,
)
from sgc.copywriter import channel_copy, compose
from sgc.facts import Facts, load_facts
from sgc.repo import channels as channels_repo
from sgc.repo import runs as runs_repo
from sgc.repo._util import utcnow

#: Work in flight first, then the states that need a person, then the outcomes.
STATE_ORDER: tuple[str, ...] = (
    "running",
    "waiting",
    "ready",
    "new",
    "manual",
    "failed",
    "rejected",
    "skipped",
    "posted",
)

STATE_LABELS: dict[str, str] = {
    "new": "not started",
    "running": "running",
    "waiting": "needs you",
    "ready": "ready to post",
    "manual": "manual",
    "failed": "failed",
    "rejected": "rejected",
    "skipped": "skipped",
    "posted": "posted",
}

STATE_TONES: dict[str, str] = {
    "new": "new",
    "running": "blue",
    "waiting": "amber",
    "ready": "amber",
    "manual": "violet",
    "failed": "red",
    "rejected": "red",
    "skipped": "new",
    "posted": "green",
}

#: ``.ltile`` classes that exist in console.css.  A rejected room reuses the
#: red ``failed`` tile the mockup already draws for a moderator removal.
TILE_CLASSES: dict[str, str] = {
    "new": "new",
    "running": "running",
    "waiting": "waiting",
    "ready": "waiting",
    "manual": "manual",
    "failed": "failed",
    "rejected": "failed",
    "skipped": "skipped",
    "posted": "posted",
}

#: The mockup colours the icon square by platform, not by state.
PLATFORM_LETTERS: dict[str, str] = {
    "reddit": "r",
    "meetup": "m",
    "discord": "d",
    "linkedin": "in",
    "other": "c",
}

PLATFORM_ICON_STYLES: dict[str, str] = {
    "reddit": "background:#4d2019;border:1px solid #683127;color:#e19987",
    "meetup": "background:#4d1919;border:1px solid #682727;color:#e08383",
    "discord": "background:#1f194d;border:1px solid #2f2768;color:#766cd8",
    "linkedin": "background:#14304d;border:1px solid #1f4668;color:#7fb0d8",
    "other": "background:#223144;border:1px solid #30455f;color:#abbbce",
}

#: What each recorded action is called in the room's history.
HISTORY_LABELS: dict[str, str] = {
    "post_reddit": "Draft & post",
    "dm_meetup": "Draft & send",
    "manual_steps": "Manual steps",
    "regenerate_copy": "Regenerated the copy",
    "mark_posted": "Marked posted",
    "mark_rejected": "Marked rejected",
    "mark_skipped": "Marked skipped",
}


# ---------------------------------------------------------------------------
# Tile state
# ---------------------------------------------------------------------------


def _run_for(row: Mapping[str, Any], runs_by_id: Mapping[str, Mapping[str, Any]]):
    run_id = str(row.get("last_run_id") or "")
    return runs_by_id.get(run_id) if run_id else None


def display_state(
    row: Mapping[str, Any], run: Optional[Mapping[str, Any]] = None
) -> str:
    """Which of the nine tile states this room is in.

    The browser run wins while it is live or waiting; a recorded human outcome
    wins over the derived "manual" state; a Meetup group whose notes say
    messaging is disabled is skipped even before anyone records that, because
    there is no automation to attempt and saying "not started" would lie.
    """
    state = run_state(run)
    status = str(row.get("status") or "new")
    if state in ("queued", "running"):
        return "running"
    if state == "needs_human":
        return "waiting"
    if status == "posted":
        return "posted"
    # A recorded rejection/skip is final data; a later failed retry must not
    # hide the reason the tile is supposed to show (PRD 48 §7.5).
    if status == "rejected":
        return "rejected"
    if status == "skipped":
        return "skipped"
    if state == "ready":
        return "ready"
    if state == "failed":
        return "failed"
    if messaging_disabled(row):
        return "skipped"
    if action_for(row) == "manual_steps":
        return "manual"
    return "new"


def reason_for(row: Mapping[str, Any]) -> str:
    """The recorded reason for an outcome, never invented."""
    reason = str(row.get("outcome_reason") or "").strip()
    if reason:
        return reason
    if messaging_disabled(row):
        return "messaging disabled"
    return str(row.get("skip_reason") or "").strip()


def chip_label(state: str, row: Mapping[str, Any]) -> str:
    """The chip text; the Meetup skip keeps the mockup's exact wording."""
    if state == "skipped" and messaging_disabled(row):
        return "skipped · messaging disabled"
    return STATE_LABELS.get(state, state)


def _mailto(row: Mapping[str, Any], facts: Optional[Facts] = None) -> str:
    copy = channel_copy(row, facts)
    return (
        f"mailto:{organizer_email(row)}?subject={quote(copy['title'])}"
        f"&body={quote(copy['text'])}"
    )


def _meta(row: Mapping[str, Any], state: str) -> str:
    if state == "running":
        return "filling the composer…"
    if state == "waiting":
        return "needs you in Chrome"
    if state == "ready":
        return "check Chrome, then record it"
    if state == "posted":
        when = day_label(row.get("posted_at"))
        return when or "posted"
    if state in ("rejected", "skipped"):
        when = day_label(row.get("posted_at") or row.get("updated_at"))
        return when or "recorded"
    if state == "manual":
        return f"{len(manual_steps(row))} steps"
    if state == "failed":
        return "the run stopped — see log"
    stored = str((row.get("copy") or {}).get("text") or "").strip()
    return "saved copy" if stored else "draft from facts"


def _action(row: Mapping[str, Any], state: str) -> dict[str, Any]:
    channel_id = str(row.get("channel_id") or "")
    platform = str(row.get("platform") or "other")
    detail = f"/volunteers/communities/{channel_id}"
    if state == "running":
        return {"kind": "none", "label": "Running", "style": "", "href": ""}
    if state == "new":
        return {
            "kind": "run",
            "label": ACTION_LABELS.get(action_for(row), "Draft"),
            "style": "primary",
            "href": f"/volunteers/communities/{channel_id}/run",
        }
    if state == "waiting":
        return {
            "kind": "run",
            "label": "Resume",
            "style": "go",
            "href": f"/volunteers/communities/{channel_id}/run",
        }
    if state == "failed":
        return {
            "kind": "run",
            "label": "Retry",
            "style": "primary",
            "href": f"/volunteers/communities/{channel_id}/run",
        }
    if state == "ready":
        return {"kind": "link", "label": "Record outcome", "style": "go", "href": detail}
    if state == "posted":
        target = str(row.get("posted_url") or row.get("target_url") or "").strip()
        label = {
            "reddit": "View thread",
            "meetup": "Open chat",
        }.get(platform, "View post")
        if target:
            return {
                "kind": "link",
                "label": label,
                "style": "",
                "href": target,
                "external": True,
            }
        return {
            "kind": "none",
            "label": label,
            "style": "",
            "href": "",
            "title": "No live URL is recorded on this channel.",
        }
    if state == "rejected":
        return {"kind": "link", "label": "See reason", "style": "", "href": detail}
    if state == "manual":
        return {"kind": "link", "label": "Steps", "style": "", "href": detail}
    if state == "skipped":
        if platform == "meetup" and messaging_disabled(row):
            return {
                "kind": "mailto",
                "label": "Email organizer",
                "style": "ghost",
                "href": _mailto(row),
            }
        return {"kind": "link", "label": "Why", "style": "ghost", "href": detail}
    return {"kind": "none", "label": "—", "style": "", "href": ""}


def build_tile(
    row: Mapping[str, Any], run: Optional[Mapping[str, Any]] = None
) -> dict[str, Any]:
    """One channel + its last run as the grid, the JSON endpoint and the detail view it."""
    state = display_state(row, run)
    platform = str(row.get("platform") or "other")
    reason = reason_for(row)
    shown_reason = reason if state in ("rejected", "skipped") else ""
    channel_id = str(row.get("channel_id") or "")
    run_id = str(run.get("_id") or "") if run else ""
    steps = len((run.get("params") or {}).get("steps") or []) if run else 0
    return {
        "channel_id": channel_id,
        "name": str(row.get("name") or channel_id),
        "platform": platform,
        "platform_label": platform_label(platform),
        "campaign_slug": str(row.get("campaign_slug") or ""),
        "state": state,
        "css": TILE_CLASSES.get(state, "new"),
        "label": chip_label(state, row),
        "tone": STATE_TONES.get(state, "new"),
        "icon": PLATFORM_LETTERS.get(platform, "c"),
        "icon_style": PLATFORM_ICON_STYLES.get(platform, PLATFORM_ICON_STYLES["other"]),
        "description": description(row, shown_reason),
        "reason": shown_reason,
        "target_url": str(row.get("target_url") or ""),
        "action": _action(row, state),
        "meta": _meta(row, state),
        "run_id": run_id,
        "run_status_base": f"/volunteers/communities/{channel_id}/run",
        "progress": min(90, 15 + steps * 20) if state == "running" else 0,
        "priority": int(row.get("priority") or 999),
        "manual": action_for(row) == "manual_steps",
    }


def build_tiles(
    rows: Iterable[Mapping[str, Any]],
    runs_by_id: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    tiles = [build_tile(row, _run_for(row, runs_by_id)) for row in rows]
    tiles.sort(
        key=lambda tile: (
            STATE_ORDER.index(tile["state"]),
            tile["priority"],
            tile["name"].lower(),
        )
    )
    return tiles


def filter_tiles(tiles: Iterable[Mapping[str, Any]], key: str = "all") -> list[dict[str, Any]]:
    """The tiles a segment shows; an unknown key is the All view."""
    platforms = platforms_for(key)
    return [tile for tile in tiles if tile["platform"] in platforms]


def platform_counts(tiles: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    """The number on each segment, from the unfiltered tile list."""
    tiles = list(tiles)
    return {
        name: sum(1 for tile in tiles if tile["platform"] in platforms)
        for name, _label, platforms in FILTERS
    }


def segments(counts: Mapping[str, int], selected: str) -> list[dict[str, Any]]:
    """The segmented filter as data the template renders as buttons."""
    return [
        {
            "key": name,
            "label": label,
            "count": int(counts.get(name, 0)),
            "on": name == selected,
        }
        for name, label, _platforms in FILTERS
    ]


def summarize(tiles: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    """The season-bar counts; every number is the filtered tile count."""
    tiles = list(tiles)
    counts = Counter(tile["state"] for tile in tiles)
    return {
        "total": len(tiles),
        "posted": counts["posted"],
        "draftable": sum(1 for tile in tiles if tile["state"] == "new" and not tile["manual"]),
        "need_human": counts["manual"] + counts["waiting"],
        "running": counts["running"],
        "ready": counts["ready"],
        "failed": counts["failed"],
        "rejected": counts["rejected"],
        "skipped": counts["skipped"],
        "manual": counts["manual"],
        "new": counts["new"],
        "done": counts["posted"],
    }


def season_label(rows: Iterable[Mapping[str, Any]]) -> str:
    """The campaign year(s) present in the rows, never a hardcoded season."""
    years = {
        str(slug).rsplit("-", 1)[-1]
        for slug in (row.get("campaign_slug") for row in rows)
        if slug and str(slug).rsplit("-", 1)[-1].isdigit()
    }
    return ", ".join(sorted(years)) if years else "—"


# ---------------------------------------------------------------------------
# Runs and history
# ---------------------------------------------------------------------------


def run_view(
    run: Mapping[str, Any], channel: Optional[Mapping[str, Any]] = None
) -> dict[str, Any]:
    """The JSON shape the run log polls and the page renders server-side."""
    params = run.get("params") or {}
    state = run_state(run)
    steps = [step_view(step) for step in params.get("steps") or [] if isinstance(step, dict)]
    failed = next((step for step in reversed(steps) if step["state"] == "failed"), None)
    actions: list[dict[str, Any]] = []
    if channel is not None:
        channel_id = str(channel.get("channel_id") or "")
        if state in ("ready", "needs_human", "failed"):
            actions.append(
                {
                    "kind": "link",
                    "label": "Record outcome",
                    "style": "go",
                    "href": f"/volunteers/communities/{channel_id}",
                }
            )
        target = str(channel.get("posted_url") or channel.get("target_url") or "").strip()
        if target:
            actions.append(
                {
                    "kind": "link",
                    "label": "Open in Chrome",
                    "style": "",
                    "href": target,
                    "external": True,
                }
            )
    view: dict[str, Any] = {
        "run_id": str(run.get("_id") or ""),
        "channel_id": str(params.get("channel_id") or ""),
        "channel_name": str(params.get("channel_name") or ""),
        "action": str(params.get("action") or ""),
        "status": state,
        "steps": steps,
        "screenshot": str(params.get("screenshot") or ""),
        "started_at": iso(run.get("started_at")),
        "finished_at": iso(run.get("finished_at")),
        "error": failed["message"] if failed else "",
        "actions": actions,
        "hint": run_hint(run, channel),
    }
    if channel is not None:
        view["tile"] = build_tile(channel, run)
    return view


def run_hint(
    run: Optional[Mapping[str, Any]], channel: Optional[Mapping[str, Any]] = None
) -> str:
    """The one-line hint above the run log, in the mockup's shape."""
    if not run:
        return "no run yet"
    run_id = str(run.get("_id") or "")
    name = str((channel or {}).get("name") or (run.get("params") or {}).get("channel_name") or "")
    started = clock_label(run.get("started_at"))
    bits = [f"run #{run_id[-6:]}" if run_id else "run"]
    if name:
        bits.append(name)
    if started:
        bits.append(f"started {started}")
    return " · ".join(bits)


OUTCOME_LABELS: dict[str, str] = {
    "posted": "Recorded posted",
    "rejected": "Recorded rejected",
    "skipped": "Recorded skipped",
}


def recorded_outcome(row: Mapping[str, Any]) -> Optional[dict[str, Any]]:
    """The channel's own outcome as a history entry, for imported rows.

    The 2026 outcomes arrived on the channel document, not as ``runs`` rows;
    showing them is the difference between "no history" and "rejected in 2026".
    Only used when the run history is empty, so it can never duplicate an action
    this console recorded.
    """
    status = str(row.get("status") or "")
    if status not in OUTCOME_LABELS:
        return None
    reason = reason_for(row)
    return {
        "label": OUTCOME_LABELS[status],
        "when": day_label(row.get("posted_at") or row.get("updated_at"))
        or "on the channel record",
        "tone": "good" if status == "posted" else "warn",
        "detail": reason or str(row.get("posted_url") or ""),
    }


def history_item(run: Mapping[str, Any]) -> dict[str, Any]:
    """One audit row as a timeline entry: what was tried, when, with what result."""
    params = run.get("params") or {}
    action = str(params.get("action") or "")
    label = HISTORY_LABELS.get(action, action or str(run.get("kind") or "action"))
    state = run_state(run)
    kind = str(run.get("kind") or "")
    tone = ""
    if state == "failed" or action in ("mark_rejected", "mark_skipped"):
        tone = "warn"
    elif action == "mark_posted" or state == "ready":
        tone = "good"
    detail = ""
    if kind == "community.mark":
        detail = str(params.get("reason") or params.get("posted_url") or "")
    elif kind == "community.copy":
        detail = (
            f"{params.get('length', 0)} characters"
            + (f" · limit {params['limit']}" if params.get("limit") else "")
            + (" · trimmed" if params.get("truncated") else "")
        )
    elif state:
        steps = params.get("steps") or []
        last = next(
            (step for step in reversed(steps) if isinstance(step, dict)), None
        )
        detail = str((last or {}).get("message") or state)
    return {
        "label": label,
        "when": f"{day_label(run.get('started_at'))} {clock_label(run.get('started_at'))}".strip(),
        "tone": tone,
        "detail": detail,
    }


# ---------------------------------------------------------------------------
# Mongo-backed store
# ---------------------------------------------------------------------------


class CommunityStore:
    """The communities screen's read/write path over the committed repositories."""

    def rows(self) -> list[dict[str, Any]]:
        return [row for row in channels_repo.list_channels() if is_community(row)]

    def tiles(self, platform: str = "all") -> list[dict[str, Any]]:
        rows = self.rows()
        runs_by_id: dict[str, Mapping[str, Any]] = {}
        for row in rows:
            run_id = str(row.get("last_run_id") or "")
            if run_id and run_id not in runs_by_id:
                run = runs_repo.get_run(run_id)
                if run is not None:
                    runs_by_id[run_id] = run
        return filter_tiles(build_tiles(rows, runs_by_id), platform)

    def get(self, channel_id: str) -> Optional[dict[str, Any]]:
        row = channels_repo.get_channel(channel_id)
        if row is None or not is_community(row):
            return None
        return row

    # -- browser drafts ---------------------------------------------------

    def begin_run(self, channel: Mapping[str, Any]) -> str:
        """Insert the audit row and point the channel at it; no status change."""
        channel_id = str(channel.get("channel_id") or "")
        params = {
            "channel_id": channel_id,
            "channel_name": str(channel.get("name") or ""),
            "platform": str(channel.get("platform") or ""),
            "action": action_for(channel),
            "state": "queued",
            "steps": [],
            "screenshot": "",
            "by": "console",
        }
        run_id = runs_repo.start_run("community.run", params)
        channels_repo.record_run(channel_id, str(run_id))
        return str(run_id)

    def append_step(self, run_id: str, step: Any) -> bool:
        return runs_repo.append_step(
            run_id,
            {
                "state": step.state,
                "message": step.message,
                "at": step.at,
                "screenshot": step.screenshot,
            },
        )

    def finish_run(self, run_id: str, state: str, screenshot: str, steps: int) -> bool:
        runs_repo.set_params(run_id, {"state": state, "screenshot": screenshot})
        return runs_repo.finish_run(
            run_id,
            RUN_OUTCOMES.get(state, "failed"),
            counts={"steps": steps, "screenshots": 1 if screenshot else 0},
        )

    def run(self, run_id: str) -> Optional[dict[str, Any]]:
        doc = runs_repo.get_run(run_id)
        if doc is None or doc.get("kind") != "community.run":
            return None
        return doc

    def latest_run(self) -> Optional[dict[str, Any]]:
        runs = runs_repo.list_runs("community.run", limit=1)
        return runs[0] if runs else None

    def active_run(self, channel_id: str) -> Optional[dict[str, Any]]:
        row = channels_repo.get_channel(channel_id)
        if row is None:
            return None
        run = runs_repo.get_run(str(row.get("last_run_id") or ""))
        if run is not None and run_state(run) in ("queued", "running"):
            return run
        return None

    # -- human actions ----------------------------------------------------

    def regenerate_copy(
        self, channel_id: str, facts: Optional[Facts] = None
    ) -> Optional[dict[str, Any]]:
        """Compose from facts + rules, store it, and audit the regeneration."""
        row = self.get(channel_id)
        if row is None:
            return None
        source = facts if facts is not None else load_facts()
        copy = compose(row, source)
        channels_repo.set_copy(
            channel_id,
            copy["text"],
            title=copy["title"],
            format="markdown",
            model="plain-template",
            source=copy["source"],
            generated_at=utcnow(),
            limit=copy["limit"],
            title_limit=copy["title_limit"],
            length=copy["length"],
            truncated=copy["truncated"],
            warning=copy["warning"],
        )
        run_id = runs_repo.start_run(
            "community.copy",
            {
                "channel_id": channel_id,
                "channel_name": str(row.get("name") or ""),
                "platform": str(row.get("platform") or ""),
                "action": "regenerate_copy",
                "length": copy["length"],
                "limit": copy["limit"],
                "truncated": copy["truncated"],
                "by": "console",
            },
        )
        runs_repo.finish_run(
            run_id,
            "ok",
            counts={"characters": copy["length"], "truncated": int(copy["truncated"])},
        )
        return copy

    def mark(
        self,
        channel_id: str,
        status: str,
        reason: str = "",
        url: str = "",
    ) -> Optional[dict[str, Any]]:
        """Record a person's outcome; the only writer of posted/rejected/skipped."""
        row = self.get(channel_id)
        if row is None:
            return None
        error = mark_error(status, reason, url)
        if error:
            raise ValueError(error)
        run_id = runs_repo.start_run(
            "community.mark",
            {
                "channel_id": channel_id,
                "channel_name": str(row.get("name") or ""),
                "platform": str(row.get("platform") or ""),
                "action": f"mark_{status}",
                "reason": reason.strip(),
                "posted_url": url.strip(),
                "outcome": status,
                "by": "human",
            },
        )
        channels_repo.set_outcome(
            channel_id,
            status,
            posted_url=url if status == "posted" else "",
            outcome_reason=reason,
            posted_at=utcnow() if status == "posted" else None,
            by="human",
        )
        runs_repo.finish_run(run_id, "ok", counts={"channels": 1})
        return {"channel": channels_repo.get_channel(channel_id), "run_id": str(run_id)}

    def history(self, channel_id: str, limit: int = 12) -> list[dict[str, Any]]:
        return [
            history_item(run)
            for run in runs_repo.list_for_channel(channel_id, limit=limit)
        ]


def get_community_store() -> CommunityStore:
    """FastAPI dependency; the route tests override this with a fake."""
    return CommunityStore()
