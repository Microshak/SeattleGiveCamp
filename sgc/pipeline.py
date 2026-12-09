"""Campaign send pipeline: the state machine and the pace arithmetic (PRD 46).

The state machine, the pace arithmetic and the projections take their inputs
explicitly: no database, no network, and no clock unless a caller passes
``now``.  The two tab read-model builders (:func:`delivery_view`,
:func:`queue_view`) default ``now`` to the console machine's clock so a route
can render them without plumbing a timestamp through; the tests always pass one.
The HTTP routes, the worker and the two tab templates all render from these
functions, so the number a person approves is the number the worker obeys.

The claim lock is *not* here — :mod:`sgc.claim` owns the unique ``event_key``
insert.  A campaign has two lifecycle fields and they are deliberately separate:

``status``
    the PRD 43 value (``draft``/``active``/``paused``/``done``/``archived``);
``state``
    the send pipeline: ``draft → needs_review → approved → queued → sending
    → sent``, plus ``paused`` and ``cancelled``.  Only ``approved`` may be
    queued; only ``queued``/``sending`` may send.  The worker's two internal
    events (``begin_send``, ``finish``) are never exposed by the HTTP endpoint.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Iterable, Mapping, Optional

from sgc.enums import PIPELINE_EVENTS, PIPELINE_STATES
from sgc.normalize import parse_datetime

DEFAULT_INTERVAL = 600
DEFAULT_WINDOW = ("08:00", "20:00")
MIN_INTERVAL = 60

#: The six steps the state strip draws, in order.
PIPELINE_ORDER = ("draft", "needs_review", "approved", "queued", "sending", "sent")

#: The two worker-only events; the state endpoint rejects them.
WORKER_EVENTS = ("begin_send", "finish")

_TRANSITIONS: dict[tuple[str, str], str] = {
    ("draft", "submit_for_review"): "needs_review",
    ("draft", "cancel"): "cancelled",
    ("needs_review", "approve"): "approved",
    ("needs_review", "cancel"): "cancelled",
    ("approved", "start"): "queued",
    ("approved", "cancel"): "cancelled",
    ("queued", "begin_send"): "sending",
    ("queued", "finish"): "sent",
    ("queued", "pause"): "paused",
    ("queued", "cancel"): "cancelled",
    ("sending", "finish"): "sent",
    ("sending", "pause"): "paused",
    ("sending", "cancel"): "cancelled",
    ("paused", "resume"): "queued",
    ("paused", "cancel"): "cancelled",
}

#: ``state`` -> the word the chip and the state strip print.
STATE_LABELS = {
    "draft": "draft",
    "needs_review": "needs review",
    "approved": "approved",
    "queued": "queued",
    "sending": "sending",
    "sent": "sent",
    "paused": "paused",
    "cancelled": "cancelled",
}

#: ``state`` -> a ``.chip st-*`` tone.
STATE_TONES = {
    "draft": "new",
    "needs_review": "amber",
    "approved": "blue",
    "queued": "blue",
    "sending": "amber",
    "sent": "green",
    "paused": "amber",
    "cancelled": "new",
}

EVENT_LABELS = {
    "submit_for_review": "Submit for review",
    "approve": "Approve",
    "start": "Start sending",
    "pause": "Pause after this send",
    "resume": "Resume",
    "cancel": "Cancel campaign",
}

_PRIMARY_EVENTS = frozenset({"approve", "start", "resume"})
_DANGER_EVENTS = frozenset({"cancel"})

#: A row imported before ``campaigns.state`` existed still reads as a state.
#: ``active`` becomes ``needs_review`` on purpose: an imported campaign was
#: never through this build's approval gate, so the worker must not treat it as
#: queued until a person approves it.
LEGACY_STATES = {
    "draft": "draft",
    "active": "needs_review",
    "paused": "paused",
    "done": "sent",
    "archived": "cancelled",
}

#: The run kind the worker writes; already part of ``sgc.enums.RUN_KINDS``.
WORKER_RUN_KIND = "email_send"


class DeliveryError(ValueError):
    """A delivery pace refused to save.

    ``code`` is stable; ``http_status`` is 422 for every validation failure.
    """

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.http_status = 422
        super().__init__(message)


# ---------------------------------------------------------------------------
# The state machine
# ---------------------------------------------------------------------------


def current_state(campaign: Mapping[str, Any]) -> str:
    """The campaign's pipeline state, falling back on the PRD 43 status."""
    value = str(campaign.get("state") or "").strip()
    if value in PIPELINE_STATES:
        return value
    status = str(campaign.get("status") or "").strip()
    return LEGACY_STATES.get(status, "draft")


def next_state(state: str, event: str) -> Optional[str]:
    """The state *event* moves *state* to, or ``None`` when it is illegal."""
    clean_event = str(event or "").strip()
    if clean_event not in PIPELINE_EVENTS and clean_event not in WORKER_EVENTS:
        return None
    return _TRANSITIONS.get((str(state or "").strip(), clean_event))


def can_transition(state: str, event: str) -> bool:
    """True when *event* is legal from *state*."""
    return next_state(state, event) is not None


def legal_events(state: str) -> tuple[str, ...]:
    """The public events a person may fire from *state*, in a stable order."""
    return tuple(
        event for event in PIPELINE_EVENTS if can_transition(state, event)
    )


def event_actions(state: str) -> list[dict[str, Any]]:
    """The buttons the tabs render for *state*: label, tone and event name."""
    actions: list[dict[str, Any]] = []
    for event in legal_events(state):
        actions.append(
            {
                "event": event,
                "label": EVENT_LABELS.get(event, event.replace("_", " ")),
                "primary": event in _PRIMARY_EVENTS,
                "danger": event in _DANGER_EVENTS,
            }
        )
    return actions


def state_steps(state: str) -> list[dict[str, Any]]:
    """The six state-strip steps, each marked ``done`` or ``now`` (PRD 46)."""
    current = state
    if current == "cancelled":
        current = ""
    if current == "paused":
        current = "sending"
    try:
        reached = PIPELINE_ORDER.index(current) if current else -1
    except ValueError:  # pragma: no cover - PIPELINE_STATES are all listed
        reached = -1
    steps: list[dict[str, Any]] = []
    for index, key in enumerate(PIPELINE_ORDER):
        steps.append(
            {
                "key": key,
                "label": STATE_LABELS[key],
                "number": index + 1,
                "done": index < reached,
                "now": index == reached,
            }
        )
    return steps


# ---------------------------------------------------------------------------
# Windows and pace arithmetic
# ---------------------------------------------------------------------------


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _seconds(value: Any) -> int:
    """``"08:30"`` -> ``30600``; raises ``ValueError`` for an unreadable time."""
    text = str(value or "").strip()
    parts = text.split(":")
    if len(parts) != 2:
        raise ValueError(f"{value!r} is not an HH:MM time")
    hours = int(parts[0])
    minutes = int(parts[1])
    if not 0 <= hours <= 23 or not 0 <= minutes <= 59:
        raise ValueError(f"{value!r} is not an HH:MM time")
    return hours * 3600 + minutes * 60


def normalize_hhmm(value: Any) -> str:
    """Return ``HH:MM`` for a readable time; raises ``ValueError`` otherwise."""
    total = _seconds(value)
    hours, remainder = divmod(total, 3600)
    minutes = remainder // 60
    return f"{hours:02d}:{minutes:02d}"


def window_bounds(window: Any) -> tuple[int, int]:
    """Return the window's ``(start, end)`` in seconds past midnight.

    *window* may be a ``(start, end)`` pair or a mapping with
    ``window_start``/``window_end`` keys.  A reversed window is a ``ValueError``
    because this console never overnight-sends: the form validates the same
    rule.
    """
    if isinstance(window, Mapping):
        start_value = window.get("window_start", DEFAULT_WINDOW[0])
        end_value = window.get("window_end", DEFAULT_WINDOW[1])
    else:
        values = list(window or DEFAULT_WINDOW)
        if len(values) != 2:
            raise ValueError("a window is exactly a start and an end")
        start_value, end_value = values
    start = _seconds(start_value)
    end = _seconds(end_value)
    if start >= end:
        raise ValueError("the window start must be before its end")
    return start, end


def normalize_window(window: Any) -> tuple[str, str]:
    """The window as two ``HH:MM`` strings, with the 08:00–20:00 default."""
    try:
        start, end = window_bounds(window)
    except ValueError:
        return DEFAULT_WINDOW
    return (
        f"{start // 3600:02d}:{(start % 3600) // 60:02d}",
        f"{end // 3600:02d}:{(end % 3600) // 60:02d}",
    )


def _wall(value: datetime) -> datetime:
    """A datetime as naive wall-clock time in the console machine's zone.

    A stored value is timezone-aware UTC (``tz_aware=True``); a caller's naive
    value is already wall clock and is left alone.  This is the one conversion
    the window comparisons need.
    """
    if value.tzinfo is not None:
        return value.astimezone().replace(tzinfo=None)
    return value


def _as_now_zone(wall: datetime, now: datetime) -> datetime:
    """Put a wall-clock result back in *now*'s awareness."""
    if now.tzinfo is None:
        return wall
    return wall.astimezone().astimezone(now.tzinfo)


def _clamp_to_window(wall: datetime, start: int, end: int) -> datetime:
    """Move *wall* forward to the next instant inside the window."""
    seconds = wall.hour * 3600 + wall.minute * 60 + wall.second
    if start <= seconds <= end:
        return wall
    if seconds < start:
        return datetime.combine(wall.date(), time.min) + timedelta(seconds=start)
    return datetime.combine(wall.date() + timedelta(days=1), time.min) + timedelta(
        seconds=start
    )


def window_is_open(campaign: Mapping[str, Any], now: datetime) -> bool:
    """True when *now* is inside the campaign's send window."""
    delivery = campaign.get("delivery") or {}
    try:
        start, end = window_bounds(delivery)
    except ValueError:
        start, end = window_bounds(DEFAULT_WINDOW)
    wall = _wall(now)
    seconds = wall.hour * 3600 + wall.minute * 60 + wall.second
    return start <= seconds <= end


def next_send_at(
    campaign: Mapping[str, Any],
    now: datetime,
    *,
    after: Optional[datetime] = None,
) -> datetime:
    """The earliest instant a send is permitted at or after *now*.

    It enforces all three constraints in one place: the campaign's ``start_at``
    is not in the future, the previous send (``after``) is at least
    ``interval_seconds`` old, and the send falls inside the daily window — a
    send that would land after the window closes waits until the next opening.
    The worker sends when this value is ``<= now``.
    """
    delivery = campaign.get("delivery") or {}
    interval = max(1, _int(delivery.get("interval_seconds"), DEFAULT_INTERVAL))
    window = (
        delivery.get("window_start") or DEFAULT_WINDOW[0],
        delivery.get("window_end") or DEFAULT_WINDOW[1],
    )
    try:
        start, end = window_bounds(window)
    except ValueError:
        start, end = window_bounds(DEFAULT_WINDOW)

    candidate = _wall(now)
    start_at = parse_datetime(delivery.get("start_at"))
    if start_at is not None:
        start_wall = _wall(start_at)
        if candidate < start_wall:
            candidate = start_wall
    if after is not None:
        after_wall = _wall(after)
        earliest = after_wall + timedelta(seconds=interval)
        if candidate < earliest:
            candidate = earliest
    return _as_now_zone(_clamp_to_window(candidate, start, end), now)


def send_due(
    campaign: Mapping[str, Any],
    now: datetime,
    *,
    after: Optional[datetime] = None,
) -> bool:
    """True when the worker may send exactly now."""
    return next_send_at(campaign, now, after=after) <= now


def estimate_span(
    count: Any, interval: Any, window: Any = DEFAULT_WINDOW
) -> tuple[int, int]:
    """The exact ``(continuous_seconds, windowed_seconds)`` for one pace.

    ``count × interval`` is the continuous span.  The windowed span runs from
    the first planned send to the last one, with the daily window between them:
    whole days in the window, then the remaining intervals.  Keeping the exact
    seconds is what lets the tab print ``20m`` instead of rounding through a
    tenth of an hour.
    """
    sends = max(0, _int(count))
    seconds = int(interval)
    if seconds <= 0:
        raise ValueError("interval must be a positive number of seconds")
    start, end = window_bounds(window)
    window_seconds = end - start

    continuous_seconds = sends * seconds
    if sends <= 1:
        windowed_seconds = 0
    else:
        per_day = window_seconds // seconds + 1
        days, index = divmod(sends - 1, per_day)
        windowed_seconds = days * 86400 + index * seconds
    return continuous_seconds, windowed_seconds


def estimate(count: Any, interval: Any, window: Any = DEFAULT_WINDOW) -> dict[str, Any]:
    """The time-to-send the approval screen shows, before anyone approves.

    ``count × interval`` is the continuous figure.  The windowed figure is the
    honest finish for the same sends when they stop at ``window_end`` and resume
    at ``window_start``: whole days in the window, then the remaining intervals.
    ``continuous_hours`` is rounded to a tenth of an hour; ``windowed_days`` to a
    tenth of a day — these four numbers are the JSON contract.  The tab's
    labels use :func:`estimate_span`, so display rounding never loses minutes.
    """
    sends = max(0, _int(count))
    seconds = int(interval)
    continuous_seconds, windowed_seconds = estimate_span(sends, seconds, window)
    return {
        "count": sends,
        "interval": seconds,
        "continuous_hours": round(continuous_seconds / 3600, 1),
        "windowed_days": round(windowed_seconds / 86400, 1),
    }


def windowed_finish(
    campaign: Mapping[str, Any], count: Any
) -> Optional[datetime]:
    """The wall-clock date and time of the last planned send, or ``None``.

    ``None`` means the campaign has not set ``start_at``, so an honest finish
    cannot be printed yet.
    """
    delivery = campaign.get("delivery") or {}
    sends = max(0, _int(count))
    if sends <= 0:
        return None
    start_at = parse_datetime(delivery.get("start_at"))
    if start_at is None:
        return None
    try:
        start, end = window_bounds(
            (
                delivery.get("window_start") or DEFAULT_WINDOW[0],
                delivery.get("window_end") or DEFAULT_WINDOW[1],
            )
        )
    except ValueError:
        start, end = window_bounds(DEFAULT_WINDOW)
    interval = max(1, _int(delivery.get("interval_seconds"), DEFAULT_INTERVAL))
    first = _clamp_to_window(_wall(start_at), start, end)
    if sends == 1:
        return first
    per_day = (end - start) // interval + 1
    days, index = divmod(sends - 1, per_day)
    return first + timedelta(days=days, seconds=index * interval)


def projected_send_times(
    campaign: Mapping[str, Any],
    count: Any,
    now: datetime,
    *,
    after: Optional[datetime] = None,
) -> list[datetime]:
    """The first *count* permitted send instants from *now*, one per interval."""
    sends = max(0, _int(count))
    if not sends:
        return []
    delivery = campaign.get("delivery") or {}
    interval = max(1, _int(delivery.get("interval_seconds"), DEFAULT_INTERVAL))
    times: list[datetime] = []
    cursor = next_send_at(campaign, now, after=after)
    for _ in range(sends):
        times.append(cursor)
        cursor = next_send_at(
            campaign,
            cursor + timedelta(seconds=interval),
            after=cursor,
        )
    return times


# ---------------------------------------------------------------------------
# Formatting (the copy the tabs print)
# ---------------------------------------------------------------------------


def human_interval(seconds: Any) -> str:
    """``600`` -> ``10 min``; ``1300`` -> ``21 min 40 s``."""
    total = max(0, _int(seconds))
    if total < 60:
        return f"{total} s"
    minutes, rest = divmod(total, 60)
    if rest:
        return f"{minutes} min {rest} s"
    return f"{minutes} min"


def format_duration(hours: Any) -> str:
    """A duration in hours as ``42 days`` / ``21h 20m`` / ``45m``."""
    try:
        value = float(hours)
    except (TypeError, ValueError):
        value = 0.0
    total_minutes = max(0, round(value * 60))
    if total_minutes >= 48 * 60:
        days = max(1, round(value / 24))
        return f"{days} day" if days == 1 else f"{days} days"
    whole_hours, minutes = divmod(total_minutes, 60)
    if whole_hours:
        return f"{whole_hours}h {minutes}m"
    return f"{minutes}m"


def format_days(days: Any) -> str:
    """A windowed duration in days as ``82 days`` / ``33h 10m`` / ``12h``."""
    try:
        value = float(days)
    except (TypeError, ValueError):
        value = 0.0
    if value >= 2:
        return f"{round(value)} days"
    total_minutes = max(0, round(value * 24 * 60))
    whole_hours, minutes = divmod(total_minutes, 60)
    if whole_hours and minutes:
        return f"{whole_hours}h {minutes}m"
    if whole_hours:
        return f"{whole_hours}h"
    return f"{minutes}m"


def format_time(value: Optional[datetime]) -> str:
    """``08:00`` in the tab's mono column, or an honest dash."""
    if value is None:
        return "—"
    return _wall(value).strftime("%H:%M")


def format_datetime(value: Optional[datetime]) -> str:
    """The chosen date and time for a finish label, or ``not scheduled``."""
    if value is None:
        return "not scheduled"
    return _wall(value).strftime("%d %b %Y · %H:%M")


# ---------------------------------------------------------------------------
# Delivery validation and the Tab 3 read model
# ---------------------------------------------------------------------------


def _local_today(now: Optional[datetime]) -> date:
    if now is None:
        return datetime.now().date()
    return _wall(now).date()


def _start_datetime(value: Any) -> Optional[datetime]:
    """A chosen date as local midnight, stored as an aware UTC instant."""
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        day = _wall(value).date()
    elif isinstance(value, date):
        day = value
    else:
        text = str(value).strip()
        try:
            day = datetime.strptime(text[:10], "%Y-%m-%d").date()
        except ValueError:
            raise DeliveryError(
                "invalid_start", "Start must be a date in YYYY-MM-DD form."
            ) from None
    return datetime.combine(day, time.min).astimezone().astimezone(timezone.utc)


def validate_delivery(
    interval: Any,
    window_start: Any,
    window_end: Any,
    start_at: Any,
    *,
    now: Optional[datetime] = None,
    allow_past: bool = False,
) -> dict[str, Any]:
    """Validate one pace form and return the ``campaigns.delivery`` object.

    ``allow_past`` is for reading a stored pace: once a campaign has started,
    its ``start_at`` is naturally in the past and must still render.
    """
    try:
        raw_seconds = float(str(interval).strip())
        if raw_seconds != int(raw_seconds):
            raise ValueError
        seconds = int(raw_seconds)
    except (TypeError, ValueError):
        raise DeliveryError(
            "invalid_interval", "Interval must be a whole number of seconds."
        ) from None
    if seconds < MIN_INTERVAL:
        raise DeliveryError(
            "invalid_interval",
            f"Interval must be at least {MIN_INTERVAL} seconds; {seconds} is too fast.",
        )
    try:
        start = _seconds(window_start)
        end = _seconds(window_end)
    except (TypeError, ValueError):
        raise DeliveryError(
            "invalid_window", "Window times must look like 08:00 and 20:00."
        ) from None
    if start >= end:
        raise DeliveryError(
            "invalid_window", "The window start must be before the window end."
        )
    stored_start = _start_datetime(start_at)
    if (
        stored_start is not None
        and not allow_past
        and _wall(stored_start).date() < _local_today(now)
    ):
        raise DeliveryError(
            "start_in_past", "The start date cannot be in the past."
        )
    return {
        "interval_seconds": seconds,
        "window_start": f"{start // 3600:02d}:{(start % 3600) // 60:02d}",
        "window_end": f"{end // 3600:02d}:{(end % 3600) // 60:02d}",
        "start_at": stored_start,
    }


def approval_status(template_view: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    """Whether Tab 3 may approve: a real template with no error-level check."""
    view = template_view or {}
    if not view.get("has"):
        return {
            "ok": False,
            "reason": (
                "No template is bound. Bind one on the Template tab before "
                "approving."
            ),
            "errors": [],
        }
    if not view.get("has_file"):
        return {
            "ok": False,
            "reason": (
                f"The bound template {view.get('file') or view.get('id')!r} has no "
                "file in GMailer/email. Put it back or bind another one."
            ),
            "errors": [],
        }
    checks = list(view.get("checks") or [])
    errors = [
        str(check.get("message") or "template check failed")
        for check in checks
        if str(check.get("level")) == "error"
    ]
    if errors:
        return {
            "ok": False,
            "reason": "Template check failed: " + "; ".join(errors),
            "errors": errors,
        }
    return {"ok": True, "reason": "", "errors": []}


def delivery_view(
    campaign: Mapping[str, Any],
    audience: Mapping[str, Any],
    template_view: Optional[Mapping[str, Any]] = None,
    *,
    now: Optional[datetime] = None,
    overrides: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """Tab 3's read model: stored pace, the estimate, and the approval gate."""
    stored = dict(campaign.get("delivery") or {})
    effective = validate_delivery(
        stored.get("interval_seconds") or DEFAULT_INTERVAL,
        stored.get("window_start") or DEFAULT_WINDOW[0],
        stored.get("window_end") or DEFAULT_WINDOW[1],
        stored.get("start_at"),
        now=now,
        allow_past=True,
    )
    draft = False
    invalid_override = False
    if overrides:
        candidate = dict(stored)
        for key in ("interval_seconds", "window_start", "window_end", "start_at"):
            value = overrides.get(key)
            if value not in (None, ""):
                candidate[key] = value
        if candidate != stored:
            try:
                effective = validate_delivery(
                    candidate.get("interval_seconds") or DEFAULT_INTERVAL,
                    candidate.get("window_start") or DEFAULT_WINDOW[0],
                    candidate.get("window_end") or DEFAULT_WINDOW[1],
                    candidate.get("start_at"),
                    now=now,
                    allow_past=True,
                )
            except DeliveryError:
                invalid_override = True
            else:
                draft = True

    interval = effective["interval_seconds"]
    window = (effective["window_start"], effective["window_end"])
    count = max(0, _int(audience.get("will_send")))
    estimate_values = estimate(count, interval, window)
    continuous_seconds, windowed_seconds = estimate_span(count, interval, window)
    start_at = effective["start_at"]
    finish = windowed_finish({**dict(campaign), "delivery": effective}, count)
    state = current_state(campaign)
    clock = now or datetime.now()

    return {
        "state": state,
        "state_label": STATE_LABELS.get(state, state),
        "state_tone": STATE_TONES.get(state, "new"),
        "interval_seconds": interval,
        "interval_human": human_interval(interval),
        "window_start": window[0],
        "window_end": window[1],
        "window_label": f"{window[0]}–{window[1]}",
        "start_at": start_at,
        "start_value": (
            _wall(start_at).strftime("%Y-%m-%d") if start_at is not None else ""
        ),
        "start_label": (
            _wall(start_at).strftime("%d %b %Y")
            if start_at is not None
            else "not scheduled"
        ),
        "count": count,
        "estimate": estimate_values,
        "continuous_hours": estimate_values["continuous_hours"],
        "continuous_label": format_duration(continuous_seconds / 3600),
        "windowed_days": estimate_values["windowed_days"],
        "windowed_label": format_days(windowed_seconds / 86400),
        "finish_at": finish,
        "finish_label": format_datetime(finish) if finish is not None else "not scheduled",
        "draft": draft,
        "invalid_override": invalid_override,
        "now": clock,
        "window_open": window_is_open({**dict(campaign), "delivery": effective}, clock),
        "next_send_at": next_send_at(
            {**dict(campaign), "delivery": effective}, clock
        ),
        "next_send_label": format_time(
            next_send_at({**dict(campaign), "delivery": effective}, clock)
        ),
        "approval": approval_status(template_view),
        "actions": event_actions(state),
        "legal_events": legal_events(state),
        "steps": state_steps(state),
    }


# ---------------------------------------------------------------------------
# Tab 4: the queue read model
# ---------------------------------------------------------------------------


def _event_email(row: Mapping[str, Any]) -> str:
    recipient = row.get("recipient") or {}
    return str(
        recipient.get("email_normalized") or recipient.get("email") or ""
    ).strip().lower()


def _event_sort_key(row: Mapping[str, Any]) -> str:
    value = row.get("at") or row.get("created_at") or ""
    return str(value)


_SENT = frozenset({"sent", "delivered", "replied"})


def _status_label(status: str, skip_label: str) -> str:
    if status == "skip":
        return f"skip · {skip_label.lower()}" if skip_label else "skip"
    return status


def _projection_label(value: datetime, first: Optional[datetime]) -> str:
    wall = _wall(value)
    if first is not None and _wall(first).date() != wall.date():
        return wall.strftime("%d %b %H:%M")
    return wall.strftime("%H:%M")


def queue_view(
    campaign: Mapping[str, Any],
    audience: Mapping[str, Any],
    *,
    events: Iterable[Mapping[str, Any]] = (),
    runs: Iterable[Mapping[str, Any]] = (),
    now: Optional[datetime] = None,
    limit: int = 8,
) -> dict[str, Any]:
    """Tab 4's read model: what is queued, what already left, and the passes.

    A recipient's status comes from the campaign's own ``outreach`` rows (this
    campaign's sends are not "already contacted" in Tab 1, so they stay on the
    list).  Rows that Tab 1 skips keep their skip reason here, because the queue
    is the honest "who will not get it and why" view.
    """
    clock = now or datetime.now()
    latest: dict[str, Mapping[str, Any]] = {}
    last_sent: Optional[datetime] = None
    for event in events:
        email = _event_email(event)
        if not email:
            continue
        current = latest.get(email)
        if current is None or _event_sort_key(event) >= _event_sort_key(current):
            latest[email] = event
        if str(event.get("status") or "") in _SENT:
            at = event.get("at")
            if isinstance(at, datetime):
                if last_sent is None or at > last_sent:
                    last_sent = at

    rows: list[dict[str, Any]] = []
    for item in audience.get("rows") or []:
        if not isinstance(item, Mapping):
            continue
        email = str(item.get("email_normalized") or "").strip()
        skip = str(item.get("skip") or "").strip()
        event = latest.get(email) if email else None
        if skip:
            status = "skip"
        elif event is not None:
            raw = str(event.get("status") or "").strip()
            if raw in _SENT:
                status = "sent"
            elif raw == "bounced":
                status = "bounced"
            elif raw == "failed":
                status = "failed"
            elif raw == "skipped":
                status = "skip"
            else:
                status = "queued"
        else:
            status = "queued"
        rows.append(
            {
                "name": str(item.get("name") or ""),
                "email": str(item.get("email") or email),
                "key": str(item.get("key") or ""),
                "status": status,
                "status_label": _status_label(status, str(item.get("skip_label") or "")),
                "send_at": "",
            }
        )

    queued_count = sum(1 for row in rows if row["status"] == "queued")
    projected = projected_send_times(
        campaign, queued_count, clock, after=last_sent
    )
    first_at = projected[0] if projected else None
    for row, send_at in zip(
        [item for item in rows if item["status"] == "queued"], projected
    ):
        row["send_at"] = _projection_label(send_at, first_at)

    total = len(rows)
    sent = sum(1 for row in rows if row["status"] == "sent")
    skipped = sum(1 for row in rows if row["status"] == "skip")
    failed = sum(1 for row in rows if row["status"] in ("bounced", "failed"))
    shown = rows[: max(0, int(limit))]
    last_at = projected[-1] if projected else None
    state = current_state(campaign)

    return {
        "state": state,
        "state_label": STATE_LABELS.get(state, state),
        "state_tone": STATE_TONES.get(state, "new"),
        "rows": shown,
        "total": total,
        "shown": len(shown),
        "remaining": max(0, total - len(shown)),
        "queued": queued_count,
        "sent": sent,
        "skipped": skipped,
        "failed": failed,
        "first_at": _projection_label(first_at, first_at) if first_at else "—",
        "first_datetime": first_at,
        "last_at": _projection_label(last_at, first_at) if last_at else "—",
        "last_datetime": last_at,
        "will_send": max(0, _int(audience.get("will_send"))),
        "actions": event_actions(state),
        "runs": [_run_row(run) for run in runs],
        "worker": "sgc-worker-outbound",
    }


def _run_row(run: Mapping[str, Any]) -> dict[str, Any]:
    counts = dict(run.get("counts") or {})
    duration = None
    started = run.get("started_at")
    finished = run.get("finished_at")
    if isinstance(started, datetime) and isinstance(finished, datetime):
        try:
            duration = round((finished - started).total_seconds(), 2)
        except (TypeError, ValueError):  # pragma: no cover - same tzinfo
            duration = None
    return {
        "status": str(run.get("status") or ""),
        "started_label": (
            _wall(started).strftime("%d %b %H:%M")
            if isinstance(started, datetime)
            else "—"
        ),
        "sent": _int(counts.get("sent")),
        "skipped": _int(counts.get("skipped")),
        "failed": _int(counts.get("failed")),
        "duration": f"{duration:.2f} s" if duration is not None else "—",
    }


# ---------------------------------------------------------------------------
# Rendering one outbound message (used by the worker/dry run only)
# ---------------------------------------------------------------------------


def merge_values(
    campaign: Mapping[str, Any], recipient: Mapping[str, Any]
) -> dict[str, str]:
    """The eight merge fields, filled from the campaign, the recipient, facts."""
    from sgc import facts

    facts_source = facts.load_facts()
    name = str(recipient.get("name") or "").strip()
    first = name.split()[0] if name else ""
    kind = str(recipient.get("kind") or "").strip()
    ask_amount = ""
    amount = campaign.get("goal_amount")
    if isinstance(amount, (int, float)) and amount > 0:
        ask_amount = f"${amount:,.0f}"
    signup = str(campaign.get("signup_url") or "").strip()
    if not signup:
        signup = facts_source.links.volunteer_signup or facts_source.links.apply
    return {
        "first_name": first,
        "org_name": name if kind == "org" else "",
        "event_dates": facts.event_dates(),
        "venue_line": facts.venue_line(),
        "signup_link": signup,
        "donate_link": facts.donate_url(),
        "ask_amount": ask_amount,
        "unsubscribe_url": (
            f"mailto:{facts_source.contact.email}?subject=unsubscribe"
            if facts_source.contact.email
            else ""
        ),
    }


def render(body: str, values: Mapping[str, str]) -> str:
    """Replace the known merge tokens; an empty value keeps the token visible.

    This is the same rule the template preview follows (PRD 45): a field with no
    honest value is never printed as a silent blank, and it is never invented.
    """
    from sgc.template_checks import FIELD_RE

    def replace(match: Any) -> str:
        value = values.get(match.group(1), "")
        return value if value else match.group(0)

    return FIELD_RE.sub(replace, str(body or ""))


__all__ = [
    "DEFAULT_INTERVAL",
    "DEFAULT_WINDOW",
    "DeliveryError",
    "EVENT_LABELS",
    "LEGACY_STATES",
    "MIN_INTERVAL",
    "PIPELINE_ORDER",
    "STATE_LABELS",
    "STATE_TONES",
    "WORKER_EVENTS",
    "WORKER_RUN_KIND",
    "approval_status",
    "can_transition",
    "current_state",
    "delivery_view",
    "estimate",
    "estimate_span",
    "event_actions",
    "format_datetime",
    "format_days",
    "format_duration",
    "format_time",
    "human_interval",
    "legal_events",
    "merge_values",
    "next_send_at",
    "next_state",
    "normalize_hhmm",
    "normalize_window",
    "projected_send_times",
    "queue_view",
    "render",
    "send_due",
    "state_steps",
    "validate_delivery",
    "window_bounds",
    "window_is_open",
    "windowed_finish",
]
