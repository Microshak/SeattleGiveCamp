"""Repository for the ``grants`` calendar (PRD 50).

A grant row is either an **application** (a form to fill) or a **report**
(money already committed that has to be accounted for).  Both sit in the same
calendar, grouped by ``due_date``.

:func:`overdue` and :func:`effective_status` are read-only computations: a page
render never writes ``status = overdue`` (BRIEF rule 2, mutations are POSTs).
The stored status stays whatever the last POST set.

Dates cross this boundary as :class:`datetime.date` (``YYYY-MM-DD``) and are
stored as UTC midnight :class:`datetime.datetime`, which is what the
``bsonType: date`` validator in :mod:`sgc.schema` accepts.
"""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from typing import Any, Iterable, Mapping, Optional

from pymongo.errors import DuplicateKeyError

from sgc.db import get_db
from sgc.normalize import slugify
from sgc.repo._util import envelope, utcnow

#: A row in one of these states is done; it can no longer be overdue.
TERMINAL_STATUSES = ("submitted", "awarded", "reported")

#: The stored statuses a person may move to by hand.  ``overdue`` is accepted
#: as a stored value because the enum has it, but the calendar computes it too.
TRANSITIONS: dict[str, tuple[str, ...]] = {
    "draft": ("filling", "ready", "submitted", "declined", "overdue"),
    "filling": ("draft", "ready", "submitted", "declined", "overdue"),
    "ready": ("filling", "submitted", "declined", "overdue"),
    "submitted": ("awarded", "declined"),
    "awarded": (),
    "declined": ("draft",),
    "overdue": ("draft", "filling", "ready", "submitted", "reported", "declined"),
    "report_due": ("reported", "filling", "overdue"),
    "reported": (),
}

#: Fields ``POST /money/grants/{slug}/field`` may edit.
EDITABLE_FIELDS = ("funder", "purpose", "amount", "due_date", "url", "notes")

#: The status a new row of each kind starts in.
DEFAULT_STATUS = {"application": "draft", "report": "report_due"}


class GrantError(RuntimeError):
    """A grant write that cannot be made, with a code the route can show."""

    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        super().__init__(message or code)


def _coll():
    return get_db()["grants"]


# ---------------------------------------------------------------------------
# Date coercion
# ---------------------------------------------------------------------------


def as_date(value: Any) -> Optional[date]:
    """A date, datetime or ``YYYY-MM-DD`` string as a :class:`date`."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return date.fromisoformat(value.strip()[:10])
        except ValueError:
            return None
    return None


def as_datetime(value: Any) -> Optional[datetime]:
    """Midnight UTC on *value*'s day, as the stored ``due_date``."""
    day = as_date(value)
    if day is None:
        return None
    return datetime.combine(day, time.min, tzinfo=timezone.utc)


def due_date_of(row: Mapping[str, Any]) -> Optional[date]:
    """The calendar date of *row*, tolerant of a stored datetime or string."""
    return as_date(row.get("due_date"))


def is_overdue(row: Mapping[str, Any], today: Optional[date] = None) -> bool:
    """True when the due date has passed and the row is not finished.

    The PRD's rule exactly: ``due_date < today`` and the stored status is not
    one of ``submitted``, ``awarded``, ``reported``.
    """
    due = due_date_of(row)
    if due is None:
        return False
    return due < (today or date.today()) and str(
        row.get("status") or ""
    ) not in TERMINAL_STATUSES


def effective_status(
    row: Mapping[str, Any], today: Optional[date] = None
) -> str:
    """The status a tile shows: the stored one, or ``overdue`` when past due."""
    status = str(row.get("status") or "draft")
    return "overdue" if is_overdue(row, today) else status


def can_transition(current: str, new: str) -> bool:
    """True when one stored status may follow another (the same is a no-op)."""
    if current == new:
        return True
    return new in TRANSITIONS.get(current, ())


# ---------------------------------------------------------------------------
# Coercion for writes
# ---------------------------------------------------------------------------


def _text(value: Any) -> str:
    return str(value or "").strip()


def _whole_number(value: Any, field: str) -> Optional[int]:
    if value in (None, ""):
        return None
    try:
        number = int(str(value).replace(",", "").replace("$", "").strip())
    except (TypeError, ValueError):
        raise GrantError("invalid_amount", f"{field} must be a whole number") from None
    if number < 0:
        raise GrantError("invalid_amount", f"{field} must not be negative")
    return number


def _string_list(value: Any) -> list[str]:
    """Accept a list, or one comma/newline separated field, and clean it."""
    if value in (None, ""):
        return []
    if isinstance(value, str):
        pieces = value.replace("\r", "\n").replace(",", "\n").split("\n")
        return [piece.strip() for piece in pieces if piece.strip()]
    return [str(item).strip() for item in value if str(item).strip()]


def _kind(value: Any) -> str:
    kind = _text(value) or "application"
    if kind not in DEFAULT_STATUS:
        raise GrantError("invalid_kind", f"Unknown grant kind {kind!r}")
    return kind


def _status(value: Any, kind: str) -> str:
    status = _text(value) or DEFAULT_STATUS[kind]
    if status not in TRANSITIONS:
        raise GrantError("invalid_status", f"Unknown grant status {status!r}")
    return status


def _document(row: Mapping[str, Any]) -> dict[str, Any]:
    """Normalise a create payload into a storable document."""
    funder = _text(row.get("funder"))
    if not funder:
        raise GrantError("invalid_funder", "A grant needs a funder.")
    kind = _kind(row.get("kind"))
    due = as_datetime(row.get("due_date"))
    if due is None:
        raise GrantError(
            "invalid_due_date", "A grant needs a due date in YYYY-MM-DD form."
        )
    slug = slugify(_text(row.get("slug")) or f"{funder}-{row.get('purpose') or kind}")
    if not slug:
        raise GrantError("invalid_slug", "That funder and purpose make no slug.")
    status = _status(row.get("status"), kind)
    url = _text(row.get("url")) or None
    report_due = due if kind == "report" else None
    return {
        "slug": slug,
        "funder": funder,
        "purpose": _text(row.get("purpose")),
        "amount": _whole_number(row.get("amount"), "amount"),
        "kind": kind,
        "due_date": due,
        "status": status,
        "url": url,
        "required_fields": _string_list(row.get("required_fields")),
        "required_docs": _string_list(row.get("required_docs")),
        "application": {
            "sent_at": as_datetime(row.get("application_sent_at")),
            "submitted_at": as_datetime(row.get("application_submitted_at")),
            "decision": _text(row.get("application_decision")),
            "awarded_amount": _whole_number(
                row.get("application_awarded_amount"), "awarded amount"
            ),
        },
        "report": {
            "period": _text(row.get("report_period")),
            "due_date": report_due,
            "submitted_at": as_datetime(row.get("report_submitted_at")),
        },
        **envelope(),
    }


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


def list_grants() -> list[dict[str, Any]]:
    """Every grant, in calendar order (soonest first)."""
    return list(_coll().find({}).sort([("due_date", 1), ("_id", 1)]))


def get_grant(slug: str) -> Optional[dict[str, Any]]:
    return _coll().find_one({"slug": slug})


def exists(slug: str) -> bool:
    """True when *slug* is already stored (the seed's idempotency check)."""
    return _coll().count_documents({"slug": slug}, limit=1) > 0


def due_in_month(
    year: int, month: int, rows: Optional[Iterable[Mapping[str, Any]]] = None
) -> list[dict[str, Any]]:
    """The grants whose ``due_date`` falls in *year*/*month*."""
    source = list(rows) if rows is not None else list_grants()
    return [
        row
        for row in source
        if (due := due_date_of(row)) is not None
        and due.year == int(year)
        and due.month == int(month)
    ]


def overdue(
    today: Optional[date] = None,
    rows: Optional[Iterable[Mapping[str, Any]]] = None,
) -> list[dict[str, Any]]:
    """The unfinished grants whose due date has passed."""
    source = list(rows) if rows is not None else list_grants()
    return [row for row in source if is_overdue(row, today)]


# ---------------------------------------------------------------------------
# Writes
# ---------------------------------------------------------------------------


def create_grant(row: Mapping[str, Any]) -> dict[str, Any]:
    """Insert one grant; a slug that already exists raises ``duplicate_slug``."""
    doc = _document(row)
    if exists(doc["slug"]):
        raise GrantError(
            "duplicate_slug",
            f"A grant with the slug {doc['slug']!r} already exists. Pick another name.",
        )
    try:
        _coll().insert_one(doc)
    except DuplicateKeyError:
        raise GrantError(
            "duplicate_slug",
            f"A grant with the slug {doc['slug']!r} already exists. Pick another name.",
        ) from None
    stored = get_grant(doc["slug"])
    return stored or doc


def _coerce_field(field: str, value: Any) -> Any:
    if field == "amount":
        return _whole_number(value, "amount")
    if field == "due_date":
        due = as_datetime(value)
        if due is None:
            raise GrantError(
                "invalid_due_date", "The due date must be a real date (YYYY-MM-DD)."
            )
        return due
    if field == "url":
        return _text(value) or None
    return _text(value)


def update_field(slug: str, field: str, value: Any) -> dict[str, Any]:
    """Set one editable field; returns the stored row.

    A report's ``report.due_date`` mirrors the calendar date, so changing
    ``due_date`` moves both and the tile can never disagree with the detail.
    """
    if field not in EDITABLE_FIELDS:
        raise GrantError("invalid_field", f"{field!r} is not an editable grant field")
    row = get_grant(slug)
    if row is None:
        raise GrantError("not_found", f"No grant has the slug {slug!r}.")
    values: dict[str, Any] = {field: _coerce_field(field, value), "updated_at": utcnow()}
    if field == "due_date" and row.get("kind") == "report":
        values["report.due_date"] = values["due_date"]
    _coll().update_one({"slug": slug}, {"$set": values})
    stored = get_grant(slug)
    return stored or row


def set_status(slug: str, status: str) -> dict[str, Any]:
    """Move a grant to *status*, refusing a transition the calendar forbids."""
    row = get_grant(slug)
    if row is None:
        raise GrantError("not_found", f"No grant has the slug {slug!r}.")
    if status not in TRANSITIONS:
        raise GrantError("invalid_status", f"Unknown grant status {status!r}")
    current = str(row.get("status") or "draft")
    if not can_transition(current, status):
        raise GrantError(
            "invalid_transition",
            f"A grant cannot go from {current!r} to {status!r}.",
        )
    _coll().update_one(
        {"slug": slug}, {"$set": {"status": status, "updated_at": utcnow()}}
    )
    return get_grant(slug) or row


def record_application(slug: str, **values: Any) -> bool:
    """Set one or more ``application.*`` values (sent/submitted/decision/award)."""
    allowed = {"sent_at", "submitted_at", "decision", "awarded_amount"}
    update = {
        f"application.{key}": value for key, value in values.items() if key in allowed
    }
    if not update:
        return False
    update["updated_at"] = utcnow()
    return _coll().update_one({"slug": slug}, {"$set": update}).matched_count == 1


def record_report(slug: str, **values: Any) -> bool:
    """Set one or more ``report.*`` values (period/due_date/submitted_at)."""
    allowed = {"period", "due_date", "submitted_at"}
    update = {f"report.{key}": value for key, value in values.items() if key in allowed}
    if not update:
        return False
    update["updated_at"] = utcnow()
    return _coll().update_one({"slug": slug}, {"$set": update}).matched_count == 1
