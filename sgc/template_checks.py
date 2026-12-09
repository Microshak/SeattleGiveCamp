"""Template checks: the six mistakes that cost money, as pure functions (PRD 45).

The editor shows a short list under the preview.  Every check returns
``{"level": "ok" | "warn" | "error", "message": str}`` and the list is always in
the PRD's order:

1. ``{{venue_line}}`` is used and no street address is typed into the copy;
2. ``{{event_dates}}`` is used and no literal year or month is typed in;
3. ``{{unsubscribe_url}}`` is present;
4. every ``{{field}}`` is one of the eight known merge fields;
5. a plain-text alternative exists (``plain_text`` is the companion text, when
   the caller has one — the HTML alone cannot prove it exists);
6. a tax-deductibility/EIN line is there when the copy asks for money.

Nothing here opens a file, a database or the network.  The route supplies the
companion plain-text body (a sibling ``.txt`` file when one exists) and the
campaign's subject; tests call the functions with literals.
"""

from __future__ import annotations

import re
from typing import Any, Optional

#: The merge fields the sender and the preview know how to fill.  Every other
#: ``{{...}}`` is an error, because it would reach a recipient unfilled.
KNOWN_FIELDS: tuple[str, ...] = (
    "first_name",
    "org_name",
    "event_dates",
    "venue_line",
    "signup_link",
    "donate_link",
    "ask_amount",
    "unsubscribe_url",
)

FIELD_RE = re.compile(r"\{\{\s*([^{}\s]+)\s*\}\}")

#: Street suffixes.  ``123 Main Street`` and ``1 Microsoft Way`` both match;
#: ``Microsoft Building 122`` is caught by ``BUILDING_RE`` instead.
_STREET_SUFFIXES = (
    "street",
    "st",
    "avenue",
    "ave",
    "boulevard",
    "blvd",
    "road",
    "rd",
    "drive",
    "dr",
    "place",
    "pl",
    "lane",
    "ln",
    "parkway",
    "pkwy",
    "highway",
    "hwy",
    "court",
    "ct",
    "way",
    "terrace",
    "ter",
    "circle",
    "cir",
    "square",
    "sq",
)

STREET_RE = re.compile(
    r"(?<![\w-])\d{1,6}\s+(?:[NSEW]\.?\s+)?"
    r"(?:[A-Z][\w.'-]*\s+){0,4}"
    r"(?:" + "|".join(_STREET_SUFFIXES) + r")\b\.?",
    re.IGNORECASE,
)
BUILDING_RE = re.compile(r"\bbuilding\s+\d+\b", re.IGNORECASE)
ADDRESS_RE = re.compile(
    STREET_RE.pattern + "|" + BUILDING_RE.pattern, re.IGNORECASE
)

_MONTHS = (
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
    "jan",
    "feb",
    "mar",
    "apr",
    "jun",
    "jul",
    "aug",
    "sep",
    "sept",
    "oct",
    "nov",
    "dec",
)
DATE_RE = re.compile(
    r"\b(?:" + "|".join(_MONTHS) + r")\b|\b(?:19|20)\d{2}\b",
    re.IGNORECASE,
)

MONEY_RE = re.compile(
    r"\{\{\s*(?:ask_amount|donate_link)\s*\}\}"
    r"|\b(?:donate|donation|donations|giving|givebutter)\b",
    re.IGNORECASE,
)
EIN_RE = re.compile(
    r"\bein\b|\b501\s*\(?c\)?\s*\(?3\)?|\btax[\s-]?(?:deductible|exempt)\b",
    re.IGNORECASE,
)

OK = "ok"
WARN = "warn"
ERROR = "error"


def _check(level: str, message: str) -> dict[str, str]:
    return {"level": level, "message": message}


def _first_match(lines: list[str], pattern: re.Pattern[str]) -> Optional[tuple[int, str]]:
    """The first ``(line number, matched text)`` for *pattern*, or ``None``."""
    for number, line in enumerate(lines, start=1):
        match = pattern.search(line)
        if match:
            return number, match.group(0).strip()
    return None


def _venue_check(html: str) -> dict[str, str]:
    lines = html.splitlines() or [html]
    found = _first_match(lines, ADDRESS_RE)
    if found is not None:
        number, value = found
        return _check(
            ERROR,
            f'Line {number}: hardcoded address "{value}" — replace it with '
            "{{venue_line}} so the venue is never stale.",
        )
    if re.search(r"\{\{\s*venue_line\s*\}\}", html):
        return _check(
            OK,
            "Uses {{venue_line}} — it reads facts.yaml and cannot print a stale venue.",
        )
    return _check(
        WARN,
        "No {{venue_line}} in the body — the email will not say where the event is.",
    )


def _dates_check(html: str) -> dict[str, str]:
    lines = html.splitlines() or [html]
    found = _first_match(lines, DATE_RE)
    if found is not None:
        number, value = found
        return _check(
            ERROR,
            f'Line {number}: literal date "{value}" — replace it with '
            "{{event_dates}} so the email is never a year out of date.",
        )
    if re.search(r"\{\{\s*event_dates\s*\}\}", html):
        return _check(
            OK,
            "Uses {{event_dates}} — it reads facts.yaml and cannot print last year's date.",
        )
    return _check(
        WARN,
        "No {{event_dates}} in the body — the email will not say when the event is.",
    )


def _unsubscribe_check(html: str) -> dict[str, str]:
    if re.search(r"\{\{\s*unsubscribe_url\s*\}\}", html):
        return _check(OK, "Unsubscribe link present.")
    return _check(
        ERROR,
        "No {{unsubscribe_url}} — every recipient must be able to opt out.",
    )


def _fields(html: str, subject: str) -> list[str]:
    text = html + "\n" + subject
    return [match.group(1) for match in FIELD_RE.finditer(text)]


def _unknown_fields_check(html: str, subject: str) -> dict[str, str]:
    seen: list[str] = []
    for name in _fields(html, subject):
        if name not in KNOWN_FIELDS and name not in seen:
            seen.append(name)
    if not seen:
        return _check(OK, "Every merge field is known.")
    listed = ", ".join("{{" + name + "}}" for name in seen)
    known = ", ".join("{{" + name + "}}" for name in KNOWN_FIELDS)
    return _check(
        ERROR,
        f"Unknown merge field(s): {listed} — known fields are {known}.",
    )


def _plain_text_check(plain_text: Optional[str]) -> dict[str, str]:
    if plain_text is not None and plain_text.strip():
        return _check(OK, "Plain-text alternative present.")
    return _check(
        WARN,
        "Plain-text body missing — some clients will show HTML only.",
    )


def _ein_check(html: str) -> dict[str, str]:
    if not MONEY_RE.search(html):
        return _check(OK, "No donation ask — no EIN line needed.")
    if EIN_RE.search(html):
        return _check(OK, "Tax-deductibility / EIN line present.")
    return _check(
        WARN,
        "This template asks for money but has no tax-deductibility or EIN line.",
    )


def check_template(
    html: str,
    subject: str = "",
    *,
    plain_text: Optional[str] = None,
) -> list[dict[str, str]]:
    """Return the six checks for one template body and subject.

    ``subject`` is scanned for merge fields only; the hardcoded date and venue
    rules are about the body a recipient reads.  ``plain_text`` is the companion
    plain-text body when the caller has one (``None`` means there is none).
    The result is deterministic and has no side effects.
    """
    source = html or ""
    subject = subject or ""
    return [
        _venue_check(source),
        _dates_check(source),
        _unsubscribe_check(source),
        _unknown_fields_check(source, subject),
        _plain_text_check(plain_text),
        _ein_check(source),
    ]


def count_level(checks: list[dict[str, Any]], level: str) -> int:
    """How many checks carry *level*; a template can show ``2 errors``."""
    return sum(1 for check in checks if check.get("level") == level)


__all__ = [
    "ADDRESS_RE",
    "ERROR",
    "KNOWN_FIELDS",
    "OK",
    "WARN",
    "check_template",
    "count_level",
]
