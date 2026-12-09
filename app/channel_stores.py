"""The listings screen's store and its state model (PRD 47).

One tile per volunteer listing channel.  The tile's status is the *last run*
first and the channel's hand-set ``status`` second: a browser run that found a
login wall turns the tile amber even when the old deck said "posted", and only
a person's "Mark posted" writes ``status = posted``.

``build_tile``/``build_tiles`` are pure functions so the route tests can use the
same state rules against an in-memory store.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Optional
from urllib.parse import urlsplit

from sgc.repo import channels as channels_repo
from sgc.repo import runs as runs_repo
from sgc.repo._util import utcnow

#: The 13 listing platforms the design puts on this screen.  Everything else
#: (Reddit, Meetup, Discord, "other") belongs to another screen.
LISTING_PLATFORMS: tuple[str, ...] = (
    "idealist",
    "volunteermatch",
    "benevity",
    "geekwire",
    "handshake",
    "unstop",
    "devpost",
    "linkedin",
    "mlh",
    "hackerearth",
    "eventbrite",
    "craigslist",
    "nextdoor",
)

#: Display order: work in flight, then the states that need a person.
STATE_ORDER: tuple[str, ...] = (
    "running",
    "waiting",
    "ready",
    "new",
    "failed",
    "posted",
    "skipped",
)

STATE_LABELS: dict[str, str] = {
    "new": "not started",
    "running": "running",
    "waiting": "needs you",
    "ready": "ready to post",
    "posted": "posted",
    "skipped": "skipped",
    "failed": "failed",
}

STATE_TONES: dict[str, str] = {
    "new": "new",
    "running": "blue",
    "waiting": "amber",
    "ready": "amber",
    "posted": "green",
    "skipped": "new",
    "failed": "red",
}

#: ``.ltile`` classes that exist in console.css.  ``ready`` reuses ``waiting``:
#: both mean "a person has to finish this one".
TILE_CLASSES: dict[str, str] = {
    "new": "new",
    "running": "running",
    "waiting": "waiting",
    "ready": "waiting",
    "posted": "posted",
    "skipped": "skipped",
    "failed": "failed",
}

STATE_ICONS: dict[str, str] = {
    "new": "◎",
    "running": "◐",
    "waiting": "!",
    "ready": "●",
    "posted": "✓",
    "skipped": "–",
    "failed": "✗",
}

#: Inline icon colours copied from the mockup (and PRD 52's red tone).
ICON_STYLES: dict[str, str] = {
    "new": "background:#223144;border:1px solid #30455f;color:#abbbce",
    "running": "background:#192c4d;border:1px solid #273f68;color:#91abe3",
    "waiting": "background:#4d3419;border:1px solid #684627;color:#e5aa97",
    "ready": "background:#4d3419;border:1px solid #684627;color:#e5aa97",
    "posted": "background:#eaf7ee;border:1px solid #b3e2c2;color:#126b33",
    "skipped": "background:#223144;border:1px solid #30455f;color:#abbbce",
    "failed": "background:#3a1519;border:1px solid #6d2229;color:#f0929c",
}

GROUP_LABELS: dict[str, str] = {
    "running": "Running",
    "waiting": "Needs you",
    "ready": "Ready to post",
    "new": "Not started",
    "failed": "Failed",
    "posted": "Posted",
    "skipped": "Skipped",
}

GROUP_HINTS: dict[str, str] = {
    "running": "a browser run is filling the form now",
    "waiting": "a person has to sign in or clear a challenge",
    "ready": "the form is filled — check it, then mark it posted",
    "new": "never run on this machine",
    "failed": "the last run stopped with an error",
    "posted": "confirmed posted by a person",
    "skipped": "evaluated and deliberately not used",
}

#: The listing-site description and its human requirement.  This is the
#: screen's own vocabulary, not event data.
PLATFORM_INFO: dict[str, tuple[str, str]] = {
    "idealist": ("Volunteer listing", "form"),
    "volunteermatch": ("Volunteer opportunity listing", "form"),
    "benevity": ("Corporate volunteering", "login"),
    "geekwire": ("Tech events calendar", "captcha"),
    "handshake": ("University job board", "login"),
    "unstop": ("Hackathon directory", "manual"),
    "devpost": ("Hackathon page", "manual"),
    "linkedin": ("Group post + reshare", "manual"),
    "mlh": ("Hacker league membership", "manual"),
    "hackerearth": ("Hackathon directory", "manual"),
    "eventbrite": ("Event listing", "manual"),
    "craigslist": ("Local board", "manual"),
    "nextdoor": ("Neighbourhood groups", "manual"),
}

STEP_STYLES: dict[str, str] = {
    "queued": "run",
    "running": "run",
    "ready": "ok",
    "needs_human": "wait",
    "failed": "err",
}

STEP_ICONS: dict[str, str] = {"run": "●", "ok": "✓", "wait": "!", "err": "✗"}

#: What a finished run means for the audit row's coarse ``status``.
RUN_OUTCOMES: dict[str, str] = {
    "ready": "ok",
    "needs_human": "partial",
    "failed": "failed",
}


# ---------------------------------------------------------------------------
# Small renderers
# ---------------------------------------------------------------------------


def _as_datetime(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def iso(value: Any) -> str:
    moment = _as_datetime(value)
    return moment.isoformat() if moment is not None else ""


def day_label(value: Any) -> str:
    moment = _as_datetime(value)
    if moment is None:
        return ""
    return f"{moment.day} {moment.strftime('%b')}"


def clock_label(value: Any) -> str:
    moment = _as_datetime(value)
    if moment is None:
        return ""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone().strftime("%H:%M:%S")


def step_view(step: Mapping[str, Any]) -> dict[str, Any]:
    """One stored step as the template and the JSON endpoint both show it."""
    state = str(step.get("state") or "running")
    style = STEP_STYLES.get(state, "run")
    at = _as_datetime(step.get("at"))
    return {
        "state": state,
        "message": str(step.get("message") or ""),
        "at": iso(at),
        "time": clock_label(at),
        "css": style,
        "ic": STEP_ICONS[style],
        "screenshot": str(step.get("screenshot") or ""),
    }


def run_state(run: Optional[Mapping[str, Any]]) -> str:
    """The fine-grained state of a run document (``queued`` .. ``failed``)."""
    if not run:
        return ""
    params = run.get("params") or {}
    state = str(params.get("state") or "")
    if state:
        return state
    return {
        "running": "running",
        "ok": "ready",
        "partial": "needs_human",
        "failed": "failed",
    }.get(str(run.get("status") or ""), "")


def _run_actions(channel: Optional[Mapping[str, Any]], state: str) -> list[dict[str, Any]]:
    """The buttons beside the run log; a person presses every one of them."""
    channel_id = str((channel or {}).get("channel_id") or "")
    if not channel_id:
        return []
    actions: list[dict[str, Any]] = []
    if state in ("ready", "needs_human", "failed"):
        actions.append(
            {
                "kind": "post",
                "label": "Mark posted",
                "style": "go",
                "href": f"/channels/{channel_id}/mark-posted",
            }
        )
    actions.append(
        {
            "kind": "link",
            "label": "Copy listing text",
            "style": "",
            "href": f"/channels/{channel_id}/copy",
        }
    )
    return actions


def run_view(run: Mapping[str, Any], channel: Optional[Mapping[str, Any]] = None) -> dict[str, Any]:
    """The JSON shape ``GET /channels/{id}/run/{run_id}`` returns."""
    params = run.get("params") or {}
    state = run_state(run)
    steps = [step_view(step) for step in params.get("steps") or [] if isinstance(step, dict)]
    failed = next((step for step in reversed(steps) if step["state"] == "failed"), None)
    view: dict[str, Any] = {
        "run_id": str(run.get("_id") or params.get("run_id") or ""),
        "channel_id": str(params.get("channel_id") or ""),
        "channel_name": str(params.get("channel_name") or ""),
        "status": state,
        "steps": steps,
        "screenshot": str(params.get("screenshot") or ""),
        "started_at": iso(run.get("started_at")),
        "finished_at": iso(run.get("finished_at")),
        "error": failed["message"] if failed else "",
        "actions": _run_actions(channel, state),
        "hint": run_hint(run, channel),
    }
    if channel is not None:
        view["tile"] = build_tile(channel, run)
    return view


def run_hint(run: Optional[Mapping[str, Any]], channel: Optional[Mapping[str, Any]] = None) -> str:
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


# ---------------------------------------------------------------------------
# Tile state
# ---------------------------------------------------------------------------


def display_state(row: Mapping[str, Any], run: Optional[Mapping[str, Any]]) -> str:
    """Which of the seven tile states this channel is in."""
    state = run_state(run)
    status = str(row.get("status") or "new")
    if state in ("queued", "running"):
        return "running"
    if state == "needs_human":
        return "waiting"
    if status == "posted":
        return "posted"
    if state == "ready":
        return "ready"
    if state == "failed":
        return "failed"
    if status in ("skipped", "rejected"):
        return "skipped"
    return "new"


def _domain(url: str) -> str:
    try:
        host = urlsplit(url).netloc
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def _last_step(run: Optional[Mapping[str, Any]], state: Optional[str] = None) -> str:
    if not run:
        return ""
    steps = (run.get("params") or {}).get("steps") or []
    for step in reversed(steps):
        if not isinstance(step, dict):
            continue
        if state is None or step.get("state") == state:
            return str(step.get("message") or "")
    return ""


def _meta(row: Mapping[str, Any], state: str, run: Optional[Mapping[str, Any]]) -> str:
    if state == "running":
        return "filling the form…"
    if state == "waiting":
        message = _last_step(run, "needs_human")
        return message[:88] + ("…" if len(message) > 88 else "") if message else "needs you"
    if state == "ready":
        return "check Chrome, then mark posted"
    if state == "posted":
        when = day_label(row.get("posted_at"))
        return f"posted {when}" if when else "posted"
    if state == "skipped":
        reason = str(row.get("skip_reason") or "").strip()
        return reason[:88] if reason else "skipped — no reason recorded"
    if state == "failed":
        message = _last_step(run, "failed")
        return message[:88] + ("…" if len(message) > 88 else "") if message else "run failed"
    return "never posted"


def _action(row: Mapping[str, Any], state: str) -> dict[str, Any]:
    channel_id = str(row.get("channel_id") or "")
    run_url = f"/channels/{channel_id}/run"
    if state in ("new", "failed"):
        return {
            "kind": "run",
            "label": "Start" if state == "new" else "Retry",
            "style": "primary",
            "href": run_url,
        }
    if state == "waiting":
        return {"kind": "run", "label": "Resume", "style": "go", "href": run_url}
    if state == "ready":
        return {
            "kind": "mark",
            "label": "Mark posted",
            "style": "go",
            "href": f"/channels/{channel_id}/mark-posted",
        }
    if state == "running":
        return {"kind": "none", "label": "Running", "style": "", "href": ""}
    if state == "posted":
        target = str(row.get("target_url") or "").strip()
        if target:
            return {"kind": "link", "label": "View post", "style": "", "href": target}
        return {
            "kind": "none",
            "label": "View post",
            "style": "",
            "href": "",
            "title": "No live URL is recorded on this channel.",
        }
    return {
        "kind": "none",
        "label": "Why",
        "style": "ghost",
        "href": "",
        "title": str(row.get("skip_reason") or "This site was evaluated and skipped."),
    }


def build_tile(row: Mapping[str, Any], run: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    """One channel + its last run as the template and the tile poller see it."""
    state = display_state(row, run)
    platform = str(row.get("platform") or "other")
    kind, needs = PLATFORM_INFO.get(platform, ("Listing site", "manual"))
    target = str(row.get("target_url") or "")
    domain = _domain(target)
    description = kind + (f" · {domain}" if domain else "")
    run_id = str(run.get("_id") or "") if run else ""
    steps = len((run.get("params") or {}).get("steps") or []) if run else 0
    return {
        "channel_id": str(row.get("channel_id") or ""),
        "name": str(row.get("name") or row.get("channel_id") or ""),
        "platform": platform,
        "campaign_slug": str(row.get("campaign_slug") or ""),
        "state": state,
        "css": TILE_CLASSES.get(state, "new"),
        "label": STATE_LABELS.get(state, state),
        "tone": STATE_TONES.get(state, "new"),
        "icon": STATE_ICONS.get(state, "◎"),
        "icon_style": ICON_STYLES.get(state, ICON_STYLES["new"]),
        "description": description,
        "needs": needs,
        "target_url": target,
        "meta": _meta(row, state, run),
        "action": _action(row, state),
        "run_id": run_id,
        "run_status_base": f"/channels/{row.get('channel_id')}/run",
        "progress": min(90, 15 + steps * 20) if state == "running" else 0,
        "priority": int(row.get("priority") or 999),
    }


def build_tiles(
    rows: Iterable[Mapping[str, Any]], runs_by_id: Mapping[str, Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Every listing row as a tile, grouped by state order then priority."""
    tiles = [
        build_tile(row, runs_by_id.get(str(row.get("last_run_id") or "")))
        for row in rows
    ]
    tiles.sort(key=lambda tile: (STATE_ORDER.index(tile["state"]), tile["priority"], tile["name"].lower()))
    return tiles


def group_tiles(tiles: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The grid split into the design's state groups, empty groups dropped."""
    tiles = list(tiles)
    groups: list[dict[str, Any]] = []
    for state in STATE_ORDER:
        members = [tile for tile in tiles if tile["state"] == state]
        if members:
            groups.append(
                {
                    "state": state,
                    "label": GROUP_LABELS[state],
                    "hint": GROUP_HINTS[state],
                    "tiles": members,
                }
            )
    return groups


def summarize(tiles: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    """The header counts; each is the number of tiles in that state."""
    counts = Counter(tile["state"] for tile in tiles)
    return {
        "total": sum(counts.values()),
        "posted": counts["posted"],
        "needs_you": counts["waiting"] + counts["ready"],
        "not_started": counts["new"],
        "running": counts["running"],
        "failed": counts["failed"],
        "skipped": counts["skipped"],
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
# Mongo-backed store
# ---------------------------------------------------------------------------


class ChannelStore:
    """The listings screen's read/write path over the committed repositories."""

    def _rows(self) -> list[dict[str, Any]]:
        return [
            row
            for row in channels_repo.list_channels()
            if row.get("platform") in LISTING_PLATFORMS
        ]

    def tiles(self) -> list[dict[str, Any]]:
        rows = self._rows()
        runs_by_id: dict[str, Mapping[str, Any]] = {}
        for row in rows:
            run_id = str(row.get("last_run_id") or "")
            if run_id and run_id not in runs_by_id:
                run = runs_repo.get_run(run_id)
                if run is not None:
                    runs_by_id[run_id] = run
        return build_tiles(rows, runs_by_id)

    def get(self, channel_id: str) -> Optional[dict[str, Any]]:
        row = channels_repo.get_channel(channel_id)
        if row is None or row.get("platform") not in LISTING_PLATFORMS:
            return None
        return row

    def begin_run(self, channel: Mapping[str, Any]) -> str:
        """Insert the audit row and point the channel at it; no status change."""
        params = {
            "channel_id": str(channel.get("channel_id") or ""),
            "channel_name": str(channel.get("name") or ""),
            "platform": str(channel.get("platform") or ""),
            "state": "queued",
            "steps": [],
            "screenshot": "",
            "by": "console",
        }
        run_id = runs_repo.start_run("channel.run", params)
        channels_repo.record_run(str(channel.get("channel_id") or ""), str(run_id))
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
        if doc is None or doc.get("kind") != "channel.run":
            return None
        return doc

    def latest_run(self) -> Optional[dict[str, Any]]:
        return runs_repo.last_run("channel.run")

    def active_run(self, channel_id: str) -> Optional[dict[str, Any]]:
        row = channels_repo.get_channel(channel_id)
        if row is None:
            return None
        run = runs_repo.get_run(str(row.get("last_run_id") or ""))
        if run is not None and run_state(run) in ("queued", "running"):
            return run
        return None

    def mark_posted(self, channel_id: str) -> Optional[dict[str, Any]]:
        """A person's confirmation: the only path that writes ``posted``."""
        row = self.get(channel_id)
        if row is None:
            return None
        run_id = runs_repo.start_run(
            "channel.mark_posted",
            {
                "channel_id": channel_id,
                "channel_name": str(row.get("name") or ""),
                "by": "human",
            },
        )
        channels_repo.set_status(
            channel_id,
            "posted",
            posted_at=utcnow(),
            by="human",
            note="Marked posted by hand on the websites & listings screen.",
        )
        runs_repo.finish_run(run_id, "ok", counts={"channels": 1})
        return {"channel": channels_repo.get_channel(channel_id), "run_id": str(run_id)}


def get_channel_store() -> ChannelStore:
    """FastAPI dependency; the route tests override this with a fake."""
    return ChannelStore()
