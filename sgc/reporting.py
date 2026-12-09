"""Pure aggregation for the volunteer report (PRD 49).

The route fetches rows; every function here counts them.  Nothing in this module
opens a connection, reads the clock or touches the environment, so the report's
tests run offline.

Two numbers are honestly absent rather than guessed:

``opened``
    There is no tracking pixel and no plan to add one, so it is always ``None``.
``clicked``
    The ledger records sends, not clicks, so the funnel reports ``None`` and the
    template explains why.

A signup is a person row that carries the GiveButter ticket type in
``attributes.ticket_type`` **and** has the ``volunteer`` role.  The role is part
of the rule because every roster import writes it; the ticket type is what makes
the row a registration rather than a name on the accumulated volunteer list.
Both facts are written by the GiveButter import, not by this report.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Iterable, Mapping, Optional, Sequence

from sgc.normalize import normalize_email

#: Ledger states that mean "this row left the building"; a reply implies a send.
SENT_STATUSES = ("sent", "delivered", "replied")

#: The ledger state the report calls a bounce.  ``failed`` is a separate count:
#: a send that never left is not a bounce.
BOUNCED_STATUSES = ("bounced",)

#: ``people.attributes`` key holding the GiveButter "Ticket Type" column.
TICKET_ATTRIBUTE = "ticket_type"

#: ``people.attributes`` key holding the GiveButter "Date (UTC)" column.
SIGNUP_ATTRIBUTE = "signup_at"

#: The role a signup must also carry (every roster import writes one).
SIGNUP_ROLE = "volunteer"

#: The four ticket types the event sells, in the order the design lists them.
#: Aliases are what a hand-edited CSV or an older export writes.
@dataclass(frozen=True)
class TicketType:
    label: str
    aliases: tuple[str, ...]

    @property
    def choices(self) -> tuple[str, ...]:
        """Every stored spelling this bucket accepts, canonical label first."""
        return (self.label, *self.aliases)


TICKET_TYPES: tuple[TicketType, ...] = (
    TicketType(
        "Technical Volunteer",
        ("technical", "developer", "dev", "software volunteer"),
    ),
    TicketType(
        "Project Manager",
        ("pm", "project mgr", "project management", "project manager volunteer"),
    ),
    TicketType(
        "Non-technical Volunteer",
        (
            "non technical volunteer",
            "non-technical",
            "non technical",
            "nontechnical",
            "nontechnical volunteer",
        ),
    ),
    TicketType("Designer", ("design", "design volunteer", "ux designer")),
)

#: Everything that is not one of the four known types.  It is kept visible so
#: the percentages still add up instead of quietly dropping rows.
OTHER_LABEL = "Other"

#: The key :func:`template_key` returns for a row whose template is not recorded.
NO_TEMPLATE_KEY = "none"
NO_TEMPLATE_LABEL = "no template recorded"


# ---------------------------------------------------------------------------
# Small readers
# ---------------------------------------------------------------------------


def _text(value: Any) -> str:
    return str(value or "").strip()


def _status(row: Mapping[str, Any]) -> str:
    return _text(row.get("status")).lower()


def _recipient_email(row: Mapping[str, Any]) -> str:
    recipient = row.get("recipient")
    if not isinstance(recipient, Mapping):
        return ""
    return normalize_email(
        recipient.get("email_normalized") or recipient.get("email") or ""
    )


def as_date(value: Any) -> Optional[date]:
    """A ``datetime``/``date``/ISO string as a plain date; ``None`` otherwise."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = _text(value)
    if len(text) >= 10:
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None
    return None


def attribute(person: Mapping[str, Any], key: str) -> str:
    """One ``people.attributes`` value as trimmed text."""
    attributes = person.get("attributes")
    if not isinstance(attributes, Mapping):
        return ""
    return _text(attributes.get(key))


def canonical_ticket(raw: Any) -> str:
    """The bucket a stored ticket-type spelling belongs to, or ``""``."""
    text = _text(raw).lower()
    if not text:
        return ""
    for spec in TICKET_TYPES:
        if text == spec.label.lower() or text in spec.aliases:
            return spec.label
    return OTHER_LABEL


def ticket_type(person: Mapping[str, Any]) -> str:
    """The canonical ticket type of one person row, or ``""`` when unknown."""
    return canonical_ticket(attribute(person, TICKET_ATTRIBUTE))


def is_signup(person: Mapping[str, Any]) -> bool:
    """True for a volunteer-role person carrying a GiveButter ticket type."""
    if not ticket_type(person):
        return False
    return SIGNUP_ROLE in (person.get("roles") or [])


def signup_rows(people: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The people rows this report calls signups, in the order given."""
    return [person for person in people if is_signup(person)]


def person_email(person: Mapping[str, Any]) -> str:
    """The person's first usable normalized email, or ``""``."""
    for item in person.get("emails") or []:
        if isinstance(item, Mapping):
            found = normalize_email(
                item.get("address_normalized") or item.get("address") or ""
            )
            if found:
                return found
    return ""


def person_name(person: Mapping[str, Any]) -> str:
    """The display name of a person row, or the email when there is no name."""
    name = person.get("name")
    if isinstance(name, Mapping):
        full = _text(name.get("full"))
        if full:
            return full
    if isinstance(name, str) and name.strip():
        return name.strip()
    return person_email(person)


def template_key(row: Mapping[str, Any]) -> str:
    """A stable key for the template that produced one ledger row.

    The ledger has no template collection to point at; it stores whichever of
    the three labels the sender knew.  The key is only used for grouping and for
    the filtered-row links, so the first non-empty label wins.
    """
    template = row.get("template")
    if isinstance(template, Mapping):
        for field in ("template_file", "id", "subject"):
            value = _text(template.get(field))
            if value:
                return value
    return NO_TEMPLATE_KEY


def template_label(row: Mapping[str, Any]) -> str:
    """The human label for one ledger row's template."""
    template = row.get("template")
    if isinstance(template, Mapping):
        for field in ("subject", "template_file", "id"):
            value = _text(template.get(field))
            if value:
                return value
    return NO_TEMPLATE_LABEL


def _rate(part: int, whole: int) -> float:
    """A percentage that is ``0.0`` rather than a division by zero."""
    if not whole:
        return 0.0
    return round(part * 100.0 / whole, 1)


def _percentages(counts: Sequence[int]) -> list[float]:
    """Percentages that always add up to 100.0 (largest remainder, 1 dp).

    Rounding four shares independently can leave the column at 99.9 or 100.1;
    with a set target the report cannot afford that.  This distributes the
    missing tenths to the largest remainders, and returns zeros for no rows.
    """
    total = sum(counts)
    if total <= 0:
        return [0.0 for _ in counts]
    scaled = [count * 1000.0 / total for count in counts]
    floors = [math.floor(value) for value in scaled]
    missing = 1000 - sum(floors)
    order = sorted(
        range(len(counts)),
        key=lambda index: (scaled[index] - floors[index], counts[index]),
        reverse=True,
    )
    for index in order[: max(0, missing)]:
        floors[index] += 1
    return [value / 10.0 for value in floors]


def _short_date(value: date) -> str:
    return f"{value.day} {value.strftime('%b')}"


def _long_date(value: date) -> str:
    return f"{value.day} {value.strftime('%B %Y')}"


def _axis_labels(days: Sequence[date], wanted: int = 4) -> list[str]:
    """Up to *wanted* evenly spaced date labels, first and last always kept."""
    if not days:
        return []
    if len(days) <= wanted:
        return [_short_date(day) for day in days]
    step = (len(days) - 1) / (wanted - 1)
    picked = [days[round(index * step)] for index in range(wanted)]
    return [_short_date(day) for day in picked]


# ---------------------------------------------------------------------------
# The four tabs
# ---------------------------------------------------------------------------


def daily_series(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Sends per calendar day, with the quiet days kept as zeros.

    The series runs from the first dated row to the last, so a gap in the middle
    is a visible zero, not a shorter line.  Undated rows cannot be placed and
    are counted by :func:`overview` but not here.
    """
    counts: Counter[date] = Counter()
    for row in rows:
        day = as_date(row.get("at"))
        if day is not None:
            counts[day] += 1
    if not counts:
        return []
    series: list[dict[str, Any]] = []
    current = min(counts)
    last = max(counts)
    while current <= last:
        series.append({"date": current, "count": counts.get(current, 0)})
        current += timedelta(days=1)
    return series


def signup_series(people: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Signups per calendar day, with the quiet days kept as zeros.

    Only signups that carry ``attributes.signup_at`` can be placed on the line;
    :func:`types` counts every signup, dated or not, so the two numbers can
    differ and the Signups tab says so when they do.
    """
    counts: Counter[date] = Counter()
    for person in signup_rows(people):
        day = as_date(attribute(person, SIGNUP_ATTRIBUTE))
        if day is not None:
            counts[day] += 1
    if not counts:
        return []
    series: list[dict[str, Any]] = []
    current = min(counts)
    last = max(counts)
    while current <= last:
        series.append({"date": current, "count": counts.get(current, 0)})
        current += timedelta(days=1)
    return series


def cumulative(values: Sequence[int]) -> list[int]:
    """Running totals, for the cumulative signup line."""
    running: list[int] = []
    total = 0
    for value in values:
        total += int(value)
        running.append(total)
    return running


def overview(rows: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Counts for the Overview tab from the email ledger.

    ``sent`` counts every row that left — ``sent``, ``delivered`` and ``replied``
    are one mutually exclusive status each, so nothing is counted twice.
    """
    rows = list(rows)
    counts = Counter(_status(row) for row in rows)
    sent = sum(counts[status] for status in SENT_STATUSES)
    bounced = sum(counts[status] for status in BOUNCED_STATUSES)
    series = daily_series(rows)
    return {
        "total": len(rows),
        "sent": sent,
        "delivered": counts["delivered"],
        "replied": counts["replied"],
        "bounced": bounced,
        "failed": counts["failed"],
        "queued": counts["queued"],
        # No pixel has ever existed; an opened count would be invented.
        "opened": None,
        "days": len(series),
        "first_day": series[0]["date"] if series else None,
        "last_day": series[-1]["date"] if series else None,
        "reply_rate": _rate(counts["replied"], sent),
        "bounce_rate": _rate(bounced, sent),
    }


def by_template(
    rows: Iterable[Mapping[str, Any]],
    *,
    signup_emails: Iterable[str] = (),
    unsubscribes: Optional[Mapping[str, int]] = None,
) -> list[dict[str, Any]]:
    """Per-template performance, one dict per template, biggest send first.

    ``signups`` is an email match — the signup's address appears among this
    template's recipients — because the ledger has no click or landing-page data.
    The template labels it that way; it is a coincidence of identity, not proof
    that the email caused the signup.

    ``unsubscribes`` is keyed by campaign slug, because a suppression records the
    campaign, not the template.  The rate is therefore the rate of the campaigns
    that used the template, and the tab says so in one line.
    """
    wanted = set(signup_emails)
    unsubscribe_by_campaign = dict(unsubscribes or {})
    groups: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = template_key(row)
        group = groups.get(key)
        if group is None:
            group = {
                "key": key,
                "label": template_label(row),
                "sent": 0,
                "delivered": 0,
                "replied": 0,
                "bounced": 0,
                "failed": 0,
                "unsubscribes": 0,
                "signups": 0,
                "campaigns": [],
                "emails": set(),
            }
            groups[key] = group
        status = _status(row)
        if status in SENT_STATUSES:
            group["sent"] += 1
        if status == "delivered":
            group["delivered"] += 1
        elif status == "replied":
            group["replied"] += 1
        elif status == "bounced":
            group["bounced"] += 1
        elif status == "failed":
            group["failed"] += 1
        slug = _text(row.get("campaign_slug"))
        if slug and slug not in group["campaigns"]:
            group["campaigns"].append(slug)
        address = _recipient_email(row)
        if address:
            group["emails"].add(address)
    out: list[dict[str, Any]] = []
    for group in groups.values():
        campaigns = sorted(group["campaigns"])
        group["campaigns"] = campaigns
        group["unsubscribes"] = sum(
            int(unsubscribe_by_campaign.get(slug, 0)) for slug in campaigns
        )
        group["signups"] = len(wanted & group["emails"])
        group["reply_rate"] = _rate(group["replied"], group["sent"])
        group["unsubscribe_rate"] = _rate(group["unsubscribes"], group["sent"])
        group.pop("emails", None)
        out.append(group)
    out.sort(key=lambda item: (-item["sent"], item["label"].lower()))
    return out


def funnel(
    rows: Iterable[Mapping[str, Any]], people: Iterable[Mapping[str, Any]]
) -> dict[str, Any]:
    """Send → click → signup, with the untracked step marked as such.

    ``clicked`` is ``None``, not zero: the console has no link tracking, and a
    zero would read as "nobody clicked" instead of "nobody measured".
    """
    rows = list(rows)
    people = list(people)
    summary = overview(rows)
    signed_up = len(signup_rows(people))
    sent = summary["sent"]
    return {
        "sent": sent,
        "clicked": None,
        "signed_up": signed_up,
        "signed_up_percent": _rate(signed_up, sent),
        "click_tracked": False,
    }


def types(people: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """The ticket mix: counts, percentages that sum to 100, and bar widths.

    ``width`` is the bar length against the biggest bucket, matching the
    design's "bars share one scale" note.  Unknown ticket types land in ``Other``
    so the percentages still add up.
    """
    counts: Counter[str] = Counter()
    rows = signup_rows(people)
    for person in rows:
        counts[ticket_type(person)] += 1
    labels = [spec.label for spec in TICKET_TYPES]
    if counts.get(OTHER_LABEL):
        labels.append(OTHER_LABEL)
    values = [counts.get(label, 0) for label in labels]
    percentages = _percentages(values)
    biggest = max(values) if values else 0
    out = []
    for label, count, percent in zip(labels, values, percentages):
        out.append(
            {
                "label": label,
                "count": count,
                "percent": percent,
                "width": round(count * 100.0 / biggest, 1) if biggest else 0.0,
            }
        )
    return {
        "total": len(rows),
        "rows": out,
        "undated": sum(
            1
            for person in rows
            if as_date(attribute(person, SIGNUP_ATTRIBUTE)) is None
        ),
    }


def signup_summary(people: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """The Signups tab's four numbers and its dated series."""
    people = list(people)
    series = signup_series(people)
    counts = [item["count"] for item in series]
    best = max(counts) if counts else 0
    best_days = [
        item["date"] for item in series if counts and item["count"] == best and best > 0
    ]
    return {
        "total": len(signup_rows(people)),
        "days": len(series),
        "days_with_signups": sum(1 for count in counts if count),
        "best_day": best,
        "best_days": best_days,
        "first_day": series[0]["date"] if series else None,
        "last_day": series[-1]["date"] if series else None,
        "undated": sum(
            1
            for person in signup_rows(people)
            if as_date(attribute(person, SIGNUP_ATTRIBUTE)) is None
        ),
        "series": series,
    }


# ---------------------------------------------------------------------------
# SVG, generated here so the templates stay markup
# ---------------------------------------------------------------------------


def line_points(
    values: Sequence[float], width: float, height: float
) -> list[tuple[float, float]]:
    """Scale values into a box: x evenly spaced, y from the top of the box."""
    values = [float(value) for value in values]
    if not values:
        return []
    if len(values) == 1:
        xs = [0.0]
    else:
        step = float(width) / (len(values) - 1)
        xs = [round(index * step, 2) for index in range(len(values))]
    top = max(values) if max(values) > 0 else 1.0
    ys = [round(height - (value / top) * height, 2) for value in values]
    return list(zip(xs, ys))


def sparkline(values: Sequence[float], width: float, height: float) -> str:
    """SVG path data for *values* inside a ``width`` × ``height`` box."""
    points = line_points(values, width, height)
    if not points:
        return ""
    return " ".join(
        f"{'M' if index == 0 else 'L'}{x},{y}"
        for index, (x, y) in enumerate(points)
    )


def _axis(
    max_value: float, height: float, count: int = 4
) -> tuple[float, list[dict[str, Any]]]:
    """A round top value and its horizontal gridlines for a chart box."""
    top = max(float(max_value), 0.0)
    if top <= 0:
        return 1.0, [{"y": round(height, 2), "label": "0"}]
    raw_step = top / count
    magnitude = 10 ** math.floor(math.log10(raw_step)) if raw_step >= 1 else 1.0
    step = magnitude
    for factor in (1, 2, 2.5, 5, 10):
        if factor * magnitude >= raw_step:
            step = factor * magnitude
            break
    nice_top = math.ceil(top / step) * step
    ticks: list[dict[str, Any]] = []
    value = 0.0
    while value <= nice_top + step / 2:
        ticks.append(
            {
                "y": round(height - (value / nice_top) * height, 2),
                "label": f"{value:g}",
            }
        )
        value += step
    return nice_top, ticks


def line_chart(
    values: Sequence[float],
    *,
    width: float = 640,
    height: float = 150,
    left: float = 34,
    labels: Sequence[str] = (),
    axis_labels: Sequence[str] = (),
) -> dict[str, Any]:
    """A complete inline-SVG line chart: points, area, gridlines, axis labels."""
    box_width = float(width) - left
    top, ticks = _axis(max(values) if values else 0, height)
    points = line_points(values, box_width, height)
    shifted = [(round(left + x, 2), y) for x, y in points]
    area = ""
    if shifted:
        area = (
            f"{left},{height} "
            + " ".join(f"{x},{y}" for x, y in shifted)
            + f" {left + box_width},{height}"
        )
    return {
        "kind": "line",
        "width": width,
        "height": height,
        "left": left,
        "right": width,
        "path": sparkline(values, box_width, height),
        "points": " ".join(f"{x},{y}" for x, y in shifted),
        "area": area,
        "dots": [{"x": x, "y": y} for x, y in shifted],
        "ticks": ticks,
        "labels": list(labels),
        "axis_labels": list(axis_labels),
        "max": max(values) if values else 0,
        "last": (
            {"x": shifted[-1][0], "y": shifted[-1][1]} if shifted else {"x": 0, "y": 0}
        ),
    }


def bar_chart(
    values: Sequence[float],
    *,
    width: float = 640,
    height: float = 150,
    left: float = 34,
    labels: Sequence[str] = (),
    axis_labels: Sequence[str] = (),
) -> dict[str, Any]:
    """A complete inline-SVG bar chart for a daily series."""
    box_width = float(width) - left
    top, ticks = _axis(max(values) if values else 0, height)
    bars: list[dict[str, Any]] = []
    if values:
        slot = box_width / len(values)
        bar_width = max(1.0, round(slot * 0.8, 2))
        for index, value in enumerate(values):
            height_value = round((float(value) / top) * height, 2)
            if value and height_value < 1.0:
                height_value = 1.0
            bars.append(
                {
                    "x": round(left + index * slot + (slot - bar_width) / 2, 2),
                    "y": round(height - height_value, 2),
                    "width": bar_width,
                    "height": height_value,
                    "value": value,
                }
            )
    return {
        "kind": "bar",
        "width": width,
        "height": height,
        "left": left,
        "right": width,
        "bars": bars,
        "ticks": ticks,
        "labels": list(labels),
        "axis_labels": list(axis_labels),
        "max": max(values) if values else 0,
    }


def chart_for_series(
    series: Sequence[Mapping[str, Any]],
    *,
    cumulative_values: bool = False,
    width: float = 640,
    height: float = 150,
) -> Optional[dict[str, Any]]:
    """A chart dict for a ``{"date", "count"}`` series, or ``None`` when empty."""
    if not series:
        return None
    days = [item["date"] for item in series]
    counts = [int(item["count"]) for item in series]
    values: Sequence[float] = cumulative(counts) if cumulative_values else counts
    labels = [_long_date(day) for day in days]
    axis_labels = _axis_labels(days)
    if cumulative_values:
        return line_chart(
            values, width=width, height=height, labels=labels,
            axis_labels=axis_labels,
        )
    return bar_chart(
        values, width=width, height=height, labels=labels,
        axis_labels=axis_labels,
    )


__all__ = [
    "BOUNCED_STATUSES",
    "NO_TEMPLATE_KEY",
    "NO_TEMPLATE_LABEL",
    "OTHER_LABEL",
    "SENT_STATUSES",
    "SIGNUP_ATTRIBUTE",
    "SIGNUP_ROLE",
    "TICKET_ATTRIBUTE",
    "TICKET_TYPES",
    "TicketType",
    "as_date",
    "attribute",
    "bar_chart",
    "by_template",
    "canonical_ticket",
    "chart_for_series",
    "cumulative",
    "daily_series",
    "funnel",
    "is_signup",
    "line_chart",
    "line_points",
    "overview",
    "person_email",
    "person_name",
    "signup_rows",
    "signup_series",
    "signup_summary",
    "sparkline",
    "template_key",
    "template_label",
    "ticket_type",
    "types",
]
