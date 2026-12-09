"""Volunteer report (PRD 49) — the reading half of the volunteer campaign.

One page, four server-rendered tabs (CSS-only radios, no JavaScript) and one CSV
of the same numbers.  The route fetches rows; :mod:`sgc.reporting` does the
counting.  Every headline number links to the rows behind it, rendered in the
tab that owns it, because a number nobody can check is a rumour.

Nothing here sends, mutates or writes anything: the whole screen is GET.
"""

from __future__ import annotations

import csv
import io
from collections import Counter
from typing import Any, Iterable, Mapping, Optional
from urllib.parse import quote_plus

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, Response

from app.rosters import page_state
from app.templating import templates
from sgc import reporting
from sgc.facts import load_facts
from sgc.repo import campaigns as campaigns_repo
from sgc.repo import channels as channels_repo
from sgc.repo import outreach as outreach_repo
from sgc.repo import people as people_repo
from sgc.repo import suppressions as suppressions_repo

router = APIRouter()

CRUMBS = ["Volunteers", "Report"]

#: The four tabs, in the design's order.  The numbers are the URL values.
TABS = (
    ("1", "Overview"),
    ("2", "Email"),
    ("3", "Signups"),
    ("4", "Volunteer types"),
)

#: Rows per page in the table behind a headline number.
ROWS_PER_PAGE = 100

#: The ledger row sets a headline number can open, and the table's title.
#: ``sent`` is every row that left — sent, delivered or replied — because that
#: is the number the "Emails sent" stat shows; a delivered row is still a send.
EMAIL_ROWS = {
    "sent": "Emails sent",
    "delivered": "Delivered",
    "replied": "Replied",
    "bounced": "Bounced",
    "failed": "Failed",
    "queued": "Queued",
}


def _email_statuses(key: str) -> tuple[str, ...]:
    if key == "sent":
        return reporting.SENT_STATUSES
    return (key,)


#: A channel is "done" in either of these two states.
CHANNEL_DONE = ("posted", "sent")
CHANNEL_DRAFTED = ("drafted", "ready")

MISSING_DATA = (
    "MongoDB is not answering, so this report is empty. Nothing was changed and "
    "nothing was sent."
)


class ReportStore:
    """Everything the report reads, in one snapshot.

    The route depends on this object, so tests inject a fake with the same
    method and never open a connection.
    """

    def snapshot(self) -> dict[str, Any]:
        return {
            "outreach": outreach_repo.events(),
            "people": people_repo.find_people(),
            "channels": channels_repo.list_channels(),
            "suppressions": suppressions_repo.active_rows(),
            "campaigns": campaigns_repo.list_campaigns(),
            "volunteer_count": people_repo.count_people(role="volunteer"),
        }


def get_report_store() -> ReportStore:
    return ReportStore()


def _empty_snapshot() -> dict[str, Any]:
    return {
        "outreach": [],
        "people": [],
        "channels": [],
        "suppressions": [],
        "campaigns": [],
        "volunteer_count": 0,
    }


def _snapshot(store: ReportStore) -> tuple[dict[str, Any], Optional[str]]:
    try:
        return store.snapshot(), None
    except Exception:
        return _empty_snapshot(), MISSING_DATA


# ---------------------------------------------------------------------------
# Numbers — the same dict feeds the HTML and the CSV
# ---------------------------------------------------------------------------


def _roster_link(ticket: str = "") -> str:
    link = "/volunteers?stage=volunteer"
    if ticket:
        link += f"&ticket={quote_plus(ticket)}"
    return link


def _numbers(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    """Every number the page and the CSV show, computed once."""
    email_rows = [
        row
        for row in snapshot["outreach"]
        if str(row.get("channel") or "").strip() == "email"
    ]
    people = list(snapshot["people"])
    channels = list(snapshot["channels"])
    suppressions = list(snapshot["suppressions"])

    summary = reporting.overview(email_rows)
    signups = reporting.signup_rows(people)
    signup_view = reporting.signup_summary(people)
    types_view = reporting.types(people)
    funnel_view = reporting.funnel(email_rows, people)

    signup_emails = {
        address for address in (reporting.person_email(p) for p in signups) if address
    }
    unsubscribes = Counter(
        str(row.get("campaign_slug") or "")
        for row in suppressions
        if str(row.get("reason") or "") == "unsubscribe"
    )
    email_view = reporting.by_template(
        email_rows, signup_emails=signup_emails, unsubscribes=unsubscribes
    )

    names = {
        str(row.get("slug") or ""): str(row.get("name") or row.get("slug") or "")
        for row in snapshot["campaigns"]
    }
    biggest_send = max((row["sent"] for row in email_view), default=0)
    for row in email_view:
        row["campaign_labels"] = [names.get(slug, slug) for slug in row["campaigns"]]
        row["width"] = round(row["sent"] * 100.0 / biggest_send, 1) if biggest_send else 0.0

    for row in types_view["rows"]:
        row["roster_link"] = _roster_link(row["label"])

    signup_view["first_label"] = _day_label(signup_view["first_day"])
    signup_view["last_label"] = _day_label(signup_view["last_day"])
    best_day = signup_view["best_days"][0] if signup_view["best_days"] else None
    signup_view["best_label"] = _day_label(best_day)
    signup_view["best_link"] = (
        f"?tab=3&rows=signups&day={best_day.isoformat()}" if best_day else ""
    )

    channel_counts = Counter(str(row.get("status") or "") for row in channels)
    channel_stats = {
        "total": len(channels),
        "done": sum(channel_counts[status] for status in CHANNEL_DONE),
        "drafted": sum(channel_counts[status] for status in CHANNEL_DRAFTED),
        "rejected": channel_counts["rejected"],
        "skipped": channel_counts["skipped"],
        "new": channel_counts["new"] + channel_counts["linked"],
    }

    daily = reporting.daily_series(email_rows)
    return {
        "summary": summary,
        "signups": signups,
        "signup_view": signup_view,
        "types": types_view,
        "funnel": funnel_view,
        "email_rows": email_view,
        "email_count": len(email_view),
        "suppressed_count": len(suppressions),
        "suppression_reasons": dict(
            Counter(str(row.get("reason") or "unknown") for row in suppressions)
        ),
        "channels": channel_stats,
        "daily_chart": reporting.chart_for_series(daily),
        "signup_chart": reporting.chart_for_series(
            signup_view["series"], cumulative_values=True
        ),
        "target": None,
        "reached": {"target": None, "percent": None, "remaining": None},
        "roster_link": _roster_link("any"),
        "volunteer_count": int(snapshot.get("volunteer_count") or 0),
        "no_template_label": reporting.NO_TEMPLATE_LABEL,
    }


def _with_target(numbers: dict[str, Any]) -> dict[str, Any]:
    """Attach the facts.yaml target, or the honest absence of one.

    A *broken* facts file is not an unknown fact: ``FactsError`` is left to the
    console's styled error handler, exactly like the Facts and Templates screens.
    """
    target = load_facts().event.volunteer_target
    signed_up = len(numbers["signups"])
    numbers["target"] = target
    numbers["reached"] = {
        "target": target,
        "percent": round(signed_up * 100.0 / target, 1) if target else None,
        "remaining": max(0, target - signed_up) if target else None,
    }
    return numbers


# ---------------------------------------------------------------------------
# The rows behind a headline number
# ---------------------------------------------------------------------------


def _int(value: Any, default: int = 1) -> int:
    try:
        return max(1, int(str(value).strip()))
    except (TypeError, ValueError):
        return default


def _day_label(value: Any) -> str:
    day = reporting.as_date(value)
    if day is None:
        return ""
    return f"{day.day} {day.strftime('%b')}"


def _when(value: Any) -> str:
    day = reporting.as_date(value)
    if day is None:
        return "—"
    if hasattr(value, "hour"):
        return f"{day.day} {day.strftime('%b')} {value:%H:%M}"
    return f"{day.day} {day.strftime('%b %Y')}"


def _email_cells(row: Mapping[str, Any], names: Mapping[str, str]) -> list[str]:
    recipient = row.get("recipient") or {}
    who = str(recipient.get("name") or "").strip()
    email = str(recipient.get("email") or recipient.get("email_normalized") or "").strip()
    slug = str(row.get("campaign_slug") or "")
    return [
        who or email or "—",
        names.get(slug, slug or "—"),
        reporting.template_label(row),
        str(row.get("status") or "—"),
        _when(row.get("at")),
    ]


def _signup_cells(person: Mapping[str, Any]) -> list[str]:
    return [
        reporting.person_name(person) or "—",
        reporting.person_email(person) or "—",
        reporting.ticket_type(person) or "—",
        _when(reporting.attribute(person, reporting.SIGNUP_ATTRIBUTE)),
    ]


def _channel_cells(row: Mapping[str, Any]) -> list[str]:
    return [
        str(row.get("name") or "—"),
        str(row.get("platform") or "—"),
        str(row.get("status") or "—"),
        _when(row.get("posted_at")),
    ]


def _suppression_cells(row: Mapping[str, Any]) -> list[str]:
    return [
        str(row.get("email_normalized") or "—"),
        str(row.get("reason") or "—"),
        str(row.get("campaign_slug") or "—"),
        _when(row.get("at")),
    ]


def _on_day(rows: Iterable[Mapping[str, Any]], field: str, day: Any) -> list[Mapping[str, Any]]:
    wanted = reporting.as_date(day)
    if wanted is None:
        return list(rows)
    return [row for row in rows if reporting.as_date(row.get(field)) == wanted]


def _row_table(
    request: Request,
    key: str,
    *,
    numbers: Mapping[str, Any],
    snapshot: Mapping[str, Any],
    template: str,
    day: str,
    page: str,
) -> Optional[dict[str, Any]]:
    """The table for ``?rows=<key>``, or ``None`` when nothing was asked for."""
    names = {
        str(row.get("slug") or ""): str(row.get("name") or row.get("slug") or "")
        for row in snapshot["campaigns"]
    }
    email_rows = snapshot["outreach"]
    if key in EMAIL_ROWS:
        statuses = _email_statuses(key)
        selected = [
            row
            for row in email_rows
            if str(row.get("channel") or "").strip() == "email"
            and str(row.get("status") or "").lower() in statuses
        ]
        if template:
            selected = [
                row for row in selected if reporting.template_key(row) == template
            ]
        selected = _on_day(selected, "at", day)
        columns = ["Recipient", "Campaign", "Template", "Status", "When"]
        rows = [_email_cells(row, names) for row in selected]
        note = (
            "Every email ledger row in this status. The campaign column is the "
            "campaign that sent it."
        )
    elif key == "suppressed":
        selected = list(
            _on_day(snapshot["suppressions"], "at", day)
        )
        columns = ["Email", "Reason", "Campaign", "At"]
        rows = [_suppression_cells(row) for row in selected]
        note = (
            "Active suppressions: a bounced, complained or unsubscribed address "
            "the audience builder will not send to."
        )
    elif key == "signups":
        wanted = reporting.as_date(day)
        if wanted is None:
            selected = list(numbers["signups"])
        else:
            selected = [
                person
                for person in numbers["signups"]
                if reporting.as_date(
                    reporting.attribute(person, reporting.SIGNUP_ATTRIBUTE)
                )
                == wanted
            ]
        columns = ["Name", "Email", "Ticket type", "Signed up"]
        rows = [_signup_cells(person) for person in selected]
        note = (
            "Volunteer-role people carrying a ticket type. This is the same rule "
            "the report counts with, so the row count is the headline number."
        )
    elif key == "channels":
        selected = _on_day(snapshot["channels"], "posted_at", day)
        columns = ["Channel", "Platform", "Status", "Posted"]
        rows = [_channel_cells(row) for row in selected]
        note = "Every channel row the console has recorded, in any state."
    else:
        return None

    state = page_state(
        request, total=len(rows), page=_int(page), per_page=ROWS_PER_PAGE
    )
    start = (state["page"] - 1) * ROWS_PER_PAGE
    return {
        "key": key,
        "title": _rows_title(key, template),
        "count": len(rows),
        "columns": columns,
        "rows": rows[start : start + ROWS_PER_PAGE],
        "state": state,
        "note": note,
        "empty": "No rows have this number behind them.",
    }


def _rows_title(key: str, template: str) -> str:
    if key in EMAIL_ROWS:
        label = EMAIL_ROWS[key]
        if template:
            return f"{label} — {template}"
        return label
    return {
        "suppressed": "Suppressed addresses",
        "signups": "Signups",
        "channels": "Channels",
    }.get(key, key)


# ---------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------


def _active_tab(value: str) -> str:
    text = str(value or "").strip()
    return text if text in {number for number, _ in TABS} else "1"


def _context(
    request: Request,
    store: ReportStore,
    *,
    tab: str,
    rows: str,
    template: str,
    day: str,
    page: str,
) -> dict[str, Any]:
    snapshot, data_error = _snapshot(store)
    numbers = _with_target(_numbers(snapshot))
    key = str(rows or "").strip()
    table = _row_table(
        request,
        key,
        numbers=numbers,
        snapshot=snapshot,
        template=template,
        day=day,
        page=page,
    )
    active_tab = _active_tab(tab)
    return {
        **numbers,
        "data_error": data_error,
        "active_tab": active_tab,
        "tabs": TABS,
        "tab_label": dict(TABS)[active_tab],
        "rows_key": key if table else "",
        "rows_table": table,
        "data_empty": all(
            not snapshot[field] for field in ("outreach", "people", "channels")
        ),
        "active_nav": "volunteers.report",
        "crumbs": CRUMBS,
    }


@router.get("/volunteers/report", response_class=HTMLResponse)
def report(
    request: Request,
    tab: str = "1",
    rows: str = "",
    template: str = "",
    day: str = "",
    page: str = "1",
    store: ReportStore = Depends(get_report_store),
) -> HTMLResponse:
    """The four-tab report. Read-only, no JavaScript, no external request."""
    return templates.TemplateResponse(
        request,
        "volunteers/report.html",
        _context(
            request,
            store,
            tab=tab,
            rows=rows,
            template=template,
            day=day,
            page=page,
        ),
    )


# ---------------------------------------------------------------------------
# CSV — the same numbers, one row per metric
# ---------------------------------------------------------------------------


def _csv_rows(numbers: Mapping[str, Any]) -> list[list[Any]]:
    summary = numbers["summary"]
    reached = numbers["reached"]
    signup_view = numbers["signup_view"]
    channels = numbers["channels"]
    target = numbers["target"]
    rows: list[list[Any]] = [
        ["overview", "signed_up", len(numbers["signups"]),
         "volunteer-role people carrying a ticket type"],
        ["overview", "volunteer_target",
         target if target else "not set", "facts.yaml event.volunteer_target"],
        ["overview", "reached_percent",
         reached["percent"] if reached["percent"] is not None else "not set",
         "signed up / target"],
        ["overview", "emails_sent", summary["sent"], "email ledger rows that left"],
        ["overview", "delivered", summary["delivered"], "ledger status delivered"],
        ["overview", "opened", "not tracked", "no tracking pixel exists"],
        ["overview", "replied", summary["replied"], "ledger status replied"],
        ["overview", "bounced", summary["bounced"], "ledger status bounced"],
        ["overview", "failed", summary["failed"], "ledger status failed"],
        ["overview", "queued", summary["queued"], "ledger status queued"],
        ["overview", "suppressed", numbers["suppressed_count"],
         "active suppressions"],
        ["overview", "channels", channels["total"], "channel rows"],
        ["overview", "channels_posted_or_sent", channels["done"], "posted or sent"],
        ["overview", "channels_drafted", channels["drafted"], "drafted or ready"],
        ["overview", "channels_rejected", channels["rejected"], "rejected"],
        ["overview", "days_of_sends", summary["days"], "days between first and last send"],
        ["email", "templates_with_sends", len(numbers["email_rows"]), "distinct templates"],
    ]
    for row in numbers["email_rows"]:
        note = row["label"]
        rows.extend(
            [
                ["email", "sent", row["sent"], note],
                ["email", "replied", row["replied"], note],
                ["email", "signups_email_match", row["signups"], note],
                ["email", "unsubscribes", row["unsubscribes"], note],
                ["email", "unsubscribe_rate", row["unsubscribe_rate"], note],
            ]
        )
    rows.extend(
        [
            ["signups", "total", signup_view["total"], "ticket-typed volunteers"],
            ["signups", "days_of_data", signup_view["days"], "dated signup days"],
            ["signups", "days_with_a_signup", signup_view["days_with_signups"], ""],
            ["signups", "best_day", signup_view["best_day"], "most signups in one day"],
            ["signups", "click_tracked", "no", "the ledger records sends, not clicks"],
        ]
    )
    for row in numbers["types"]["rows"]:
        rows.append(["types", "signups", row["count"], row["label"]])
        rows.append(["types", "percent", row["percent"], row["label"]])
    return rows


@router.get("/volunteers/report.csv")
def report_csv(store: ReportStore = Depends(get_report_store)) -> Response:
    """``text/csv`` of the same numbers, one row per metric."""
    snapshot, _ = _snapshot(store)
    numbers = _with_target(_numbers(snapshot))
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["section", "metric", "value", "note"])
    writer.writerows(_csv_rows(numbers))
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="volunteer-report.csv"'},
    )
