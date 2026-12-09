"""Campaign audience: the materialised member list and its skip breakdown (PRD 44).

The console stores a campaign's audience as ``campaign.members[]`` — a saved set
of ``{kind: "person"|"org", id}`` references into the rosters.  It is a list you
can look at and edit by hand, not a query you compose: there is no rule language
and no filter builder here.

Everything in this module is a pure function over plain dicts.  The caller
(:class:`app.campaign_stores.CampaignStore`) loads the campaign, the roster rows,
the active suppressions and the season's outreach rows and passes them in;
nothing here opens a database, a clock or a network connection.  That is what
keeps the breakdown testable and the numbers reproducible.

The five skip reasons (``SKIP_REASONS``) render in the PRD's order: Bounced
back, Duplicates, Already contacted, Unsubscribed, No email address.  That is
**not** the precedence order.  Precedence, highest first, is::

    bounced > unsubscribed > already contacted > duplicate > no email

so an address that is both unsubscribed and listed twice is counted only under
Unsubscribed (PRD §7.7), never under Duplicates as well.  A suppressed address is
never allowed to reach "will actually send" merely because it repeats.

The arithmetic is an invariant: ``audience - sum(skipped.values()) == will_send``.
Every member row gets at most one reason, so the identity cannot drift.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable, Mapping, Optional

from sgc.normalize import normalize_email, parse_datetime

#: The five reason keys in the order the skip card renders them.
SKIP_REASONS: tuple[tuple[str, str, str], ...] = (
    ("bounced", "Bounced back", "hard bounce or marked as spam"),
    ("duplicates", "Duplicates", "same email twice in this list"),
    ("contacted", "Already contacted", "got another campaign this season"),
    ("unsubscribed", "Unsubscribed", "asked not to be emailed again"),
    ("no_email", "No email address", "name only, nothing to send to"),
)

#: Reason key -> the exact label the design fixes.
SKIP_LABELS: dict[str, str] = {key: label for key, label, _ in SKIP_REASONS}

#: Highest precedence first.  This is deliberately not the render order; see the
#: module docstring.  ``no_email`` is last because a row without an address can
#: never be bounced, unsubscribed or matched to a send.
PRECEDENCE: tuple[str, ...] = (
    "bounced",
    "unsubscribed",
    "contacted",
    "duplicates",
    "no_email",
)

#: ``suppressions.reason`` values that mean "do not send".  The schema enum is
#: ``hard_bounce`` / ``soft_bounce`` / ``spam_complaint``; the PRD's literal
#: ``bounce`` / ``complaint`` are accepted too so an older row still suppresses.
BOUNCE_REASONS = frozenset(
    {"hard_bounce", "soft_bounce", "spam_complaint", "bounce", "complaint"}
)
UNSUBSCRIBE_REASONS = frozenset({"unsubscribe"})

#: Outreach statuses that mean the message actually left.
SEND_STATUSES = frozenset({"sent", "delivered", "replied"})

MEMBER_KINDS = ("person", "org")

DOMAIN_LABELS = {"person": "First year", "org": "City"}


def _text(value: Any) -> str:
    return str(value or "").strip()


def _int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _is_active_suppression(row: Mapping[str, Any]) -> bool:
    """True unless the row was explicitly deactivated.

    Expiry is filtered by the store (``suppressions.active_rows()``): this
    function stays clock-free so its result is reproducible.
    """
    if "active" in row:
        return bool(row.get("active"))
    return True


def _suppression_email(row: Mapping[str, Any]) -> str:
    recipient = row.get("recipient") or {}
    return normalize_email(
        row.get("email_normalized")
        or row.get("email")
        or recipient.get("email_normalized")
        or recipient.get("email")
    )


def _event_email(row: Mapping[str, Any]) -> str:
    recipient = row.get("recipient") or {}
    return normalize_email(
        row.get("email_normalized")
        or recipient.get("email_normalized")
        or recipient.get("email")
    )


def _is_send(row: Mapping[str, Any]) -> bool:
    """A ledger row counts only when it is an email that actually went out."""
    status = _text(row.get("status")).lower()
    if status and status not in SEND_STATUSES:
        return False
    channel = _text(row.get("channel")).lower()
    if channel and channel != "email":
        return False
    return True


def _slug(row: Mapping[str, Any]) -> str:
    return _text(row.get("slug") or row.get("campaign_slug"))


def _is_this_campaign(campaign: Mapping[str, Any], row: Mapping[str, Any]) -> bool:
    """True when *row* belongs to the campaign being previewed.

    The slug is the primary join.  ``event_key`` is checked too: real keys look
    like ``legacy|<campaign>|<channel>|<email>`` or
    ``claim|<campaign>|<email>|<date>``, so a row that predates a slug column is
    still recognised as this campaign's own send.
    """
    slug = _text(campaign.get("slug"))
    if not slug:
        return False
    if _text(row.get("campaign_slug")) == slug:
        return True
    key = _text(row.get("event_key"))
    return bool(key) and slug in key.split("|")


def _email_parts(document: Mapping[str, Any]) -> tuple[str, str]:
    """Return ``(display_address, normalized_address)`` from a roster row."""
    for item in document.get("emails") or []:
        if not isinstance(item, Mapping):
            continue
        display = _text(item.get("address"))
        normalized = normalize_email(display or item.get("address_normalized"))
        if normalized:
            return display or normalized, normalized
    return "", ""


def _person_name(document: Mapping[str, Any]) -> str:
    name = document.get("name") or {}
    if isinstance(name, Mapping):
        return _text(name.get("full"))
    return _text(name)


def _domain(document: Mapping[str, Any], kind: str) -> tuple[str, str]:
    """The one domain column: first year for a person, city for an org."""
    if kind == "person":
        attributes = document.get("attributes") or {}
        value = attributes.get("first_year")
        return "First year", "" if value in (None, "") else str(value)
    address = document.get("address") or {}
    return "City", _text(address.get("city"))


def _index(
    rows: Optional[Iterable[Mapping[str, Any]] | Mapping[Any, Mapping[str, Any]]],
) -> dict[str, Mapping[str, Any]]:
    """Index roster rows by the string form of ``_id``."""
    if rows is None:
        return {}
    if isinstance(rows, Mapping):
        return {str(key): value for key, value in rows.items() if isinstance(value, Mapping)}
    indexed: dict[str, Mapping[str, Any]] = {}
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        identifier = row.get("_id", row.get("id"))
        if identifier not in (None, ""):
            indexed[str(identifier)] = row
    return indexed


def _member_refs(campaign: Mapping[str, Any]) -> list[dict[str, str]]:
    """The campaign's stored member references, in list order."""
    refs: list[dict[str, str]] = []
    for item in campaign.get("members") or []:
        if not isinstance(item, Mapping):
            continue
        kind = _text(item.get("kind"))
        identifier = item.get("id")
        if kind not in MEMBER_KINDS or identifier in (None, ""):
            continue
        refs.append({"kind": kind, "id": str(identifier)})
    return refs


def _resolve_one(
    member: Mapping[str, Any],
    people: Mapping[str, Mapping[str, Any]],
    organizations: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Resolve one ``{kind, id}`` reference into the table's row shape."""
    kind = _text(member.get("kind"))
    identifier = str(member.get("id", ""))
    key = f"{kind}:{identifier}"
    document: Optional[Mapping[str, Any]] = None
    if kind == "person":
        document = people.get(identifier)
    elif kind == "org":
        document = organizations.get(identifier)

    if document is None:
        return {
            "kind": kind,
            "id": identifier,
            "key": key,
            "resolved": False,
            "name": "",
            "email": "",
            "email_normalized": "",
            "domain_field": DOMAIN_LABELS.get(kind, "").lower().replace(" ", "_"),
            "domain_label": DOMAIN_LABELS.get(kind, ""),
            "domain_value": "",
            "skip": None,
            "skip_label": "",
        }

    email, normalized = _email_parts(document)
    domain_label, domain_value = _domain(document, kind)
    return {
        "kind": kind,
        "id": identifier,
        "key": key,
        "resolved": True,
        "name": _person_name(document) if kind == "person" else _text(document.get("name")),
        "email": email,
        "email_normalized": normalized,
        "domain_field": "first_year" if kind == "person" else "city",
        "domain_label": domain_label,
        "domain_value": domain_value,
        "skip": None,
        "skip_label": "",
    }


def resolve_members(
    campaign: Mapping[str, Any],
    people: Optional[Iterable[Mapping[str, Any]] | Mapping[Any, Mapping[str, Any]]] = None,
    organizations: Optional[
        Iterable[Mapping[str, Any]] | Mapping[Any, Mapping[str, Any]]
    ] = None,
) -> list[dict[str, Any]]:
    """Join ``campaign.members[]`` to the roster rows it references.

    The result is one dict per stored member, in list order, carrying the three
    editable/display columns (Name, Email, First year or City) and whether the
    roster row still exists.  A member whose row is gone is kept in the result
    rather than silently dropped: it has no address, so it is skipped as
    "No email address" and the arithmetic still balances.
    """
    people_index = _index(people)
    org_index = _index(organizations)
    return [
        _resolve_one(ref, people_index, org_index) for ref in _member_refs(campaign)
    ]


def _date_label(value: Any) -> str:
    """``2 Sep`` when a real date is known, else an honest empty string."""
    if value in (None, ""):
        return ""
    if hasattr(value, "strftime"):
        try:
            return f"{value.day} {value.strftime('%b')}"
        except (AttributeError, ValueError):  # pragma: no cover - defensive
            pass
    parsed = parse_datetime(value)
    if parsed is not None:
        return f"{parsed.day} {parsed.strftime('%b')}"
    return ""


def _event_detail(row: Mapping[str, Any]) -> dict[str, str]:
    recipient = row.get("recipient") or {}
    return {
        "campaign": _text(row.get("campaign_name"))
        or _text(row.get("campaign_slug"))
        or "another campaign",
        "slug": _text(row.get("campaign_slug")),
        "date": _date_label(row.get("at")),
        "email": normalize_email(
            row.get("email_normalized") or recipient.get("email_normalized")
        ),
    }


def _sort_key(row: Mapping[str, Any]) -> float:
    value = row.get("at")
    if isinstance(value, datetime):
        try:
            return value.timestamp()
        except (OverflowError, OSError, ValueError):  # pragma: no cover - defensive
            return 0.0
    parsed = parse_datetime(value)
    return parsed.timestamp() if parsed is not None else 0.0


def _contacted_hint(detail: Iterable[Mapping[str, str]]) -> str:
    rows = list(detail)
    if not rows:
        return "got another campaign this season"
    first = rows[0]
    if first.get("date"):
        text = f"got {first['campaign']} on {first['date']}"
    else:
        text = f"got {first['campaign']} (date not recorded)"
    if len(rows) > 1:
        text += f" +{len(rows) - 1} more"
    return text


def skip_breakdown(
    campaign: Mapping[str, Any],
    members: Optional[Iterable[Mapping[str, Any]]] = None,
    people: Optional[Iterable[Mapping[str, Any]] | Mapping[Any, Mapping[str, Any]]] = None,
    organizations: Optional[
        Iterable[Mapping[str, Any]] | Mapping[Any, Mapping[str, Any]]
    ] = None,
    suppressions: Iterable[Mapping[str, Any]] = (),
    outreach_rows: Iterable[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """The ordered breakdown, the resolved rows and the send count.

    *members* defaults to ``campaign["members"]``.  It may be raw references or
    the rows returned by :func:`resolve_members` (detected by their presence of
    ``email_normalized``).  *outreach_rows* are the season's email events for
    other campaigns; the store selects them (see the module docstring) and this
    function additionally drops any row that names this campaign.
    """
    refs = list(members) if members is not None else _member_refs(campaign)
    people_index = _index(people)
    org_index = _index(organizations)
    rows: list[dict[str, Any]] = []
    for member in refs:
        if (
            isinstance(member, Mapping)
            and "email_normalized" in member
            and "resolved" in member
        ):
            rows.append(dict(member))
        else:
            rows.append(_resolve_one(member, people_index, org_index))

    # Suppressions: one address can only have one stored reason (unique index),
    # but a caller may pass more than one; pick by precedence.
    blocked: dict[str, set[str]] = {}
    for doc in suppressions or ():
        if not isinstance(doc, Mapping) or not _is_active_suppression(doc):
            continue
        email = _suppression_email(doc)
        reason = _text(doc.get("reason")).lower()
        if not email:
            continue
        if reason in BOUNCE_REASONS:
            blocked.setdefault(email, set()).add("bounced")
        elif reason in UNSUBSCRIBE_REASONS:
            blocked.setdefault(email, set()).add("unsubscribed")

    # Already contacted: the most recent send per address, excluding this
    # campaign's own rows.
    contacted: dict[str, list[dict[str, Any]]] = {}
    for row in outreach_rows or ():
        if not isinstance(row, Mapping) or not _is_send(row):
            continue
        if _is_this_campaign(campaign, row):
            continue
        email = _event_email(row)
        if email:
            contacted.setdefault(email, []).append(dict(row))

    outcomes: list[Optional[str]] = [None] * len(rows)
    groups: dict[str, list[int]] = {}
    for index, row in enumerate(rows):
        email = _text(row.get("email_normalized"))
        if not email:
            outcomes[index] = "no_email"
            continue
        groups.setdefault(email, []).append(index)

    contacted_emails: list[str] = []
    for email, indexes in groups.items():
        reasons = blocked.get(email, set())
        if reasons:
            outcome = min(reasons, key=PRECEDENCE.index)
        elif email in contacted:
            outcome = "contacted"
            contacted_emails.append(email)
        else:
            outcome = None
        if outcome is None:
            # Keep the first occurrence; every later one is the duplicate.
            for index in indexes[1:]:
                outcomes[index] = "duplicates"
        else:
            for index in indexes:
                outcomes[index] = outcome

    skipped = {key: 0 for key, _, _ in SKIP_REASONS}
    for outcome in outcomes:
        if outcome:
            skipped[outcome] += 1

    for row, outcome in zip(rows, outcomes):
        row["skip"] = outcome
        row["skip_label"] = SKIP_LABELS.get(outcome or "", "")

    audience = len(rows)
    will_send = sum(1 for outcome in outcomes if not outcome)

    detail: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    ordered: list[tuple[float, dict[str, str]]] = []
    for email in contacted_emails:
        for row in contacted.get(email) or []:
            ordered.append((_sort_key(row), _event_detail(row)))
    ordered.sort(key=lambda pair: pair[0], reverse=True)
    for _, event in ordered:
        marker = (event["campaign"], event["date"])
        if marker in seen:
            continue
        seen.add(marker)
        detail.append(event)

    contacted_hint = _contacted_hint(detail)
    reasons: list[dict[str, Any]] = []
    for key, label, default_hint in SKIP_REASONS:
        hint = contacted_hint if key == "contacted" and detail else default_hint
        reasons.append(
            {
                "key": key,
                "label": label,
                "hint": hint,
                "count": skipped[key],
            }
        )

    return {
        "audience": audience,
        "skipped": skipped,
        "will_send": will_send,
        "reasons": reasons,
        "rows": rows,
        "contacted_detail": detail,
        "contacted_hint": contacted_hint,
    }


def audience_summary(
    campaign: Mapping[str, Any],
    members: Optional[Iterable[Mapping[str, Any]]] = None,
    people: Optional[Iterable[Mapping[str, Any]] | Mapping[Any, Mapping[str, Any]]] = None,
    organizations: Optional[
        Iterable[Mapping[str, Any]] | Mapping[Any, Mapping[str, Any]]
    ] = None,
    suppressions: Iterable[Mapping[str, Any]] = (),
    outreach_rows: Iterable[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """The reuse point for Tab 1, the Queue tab (46) and the campaign card.

    With no rows supplied it still works — it reads only what the campaign dict
    itself carries — so ``audience_summary(campaign)`` is a valid, cheap check.
    Callers that want the real roster names, suppressions and prior sends pass
    the row arguments; :class:`app.campaign_stores.CampaignStore` does.
    """
    return skip_breakdown(
        campaign,
        members=members,
        people=people,
        organizations=organizations,
        suppressions=suppressions,
        outreach_rows=outreach_rows,
    )


__all__ = [
    "BOUNCE_REASONS",
    "DOMAIN_LABELS",
    "PRECEDENCE",
    "SEND_STATUSES",
    "SKIP_LABELS",
    "SKIP_REASONS",
    "audience_summary",
    "resolve_members",
    "skip_breakdown",
]
