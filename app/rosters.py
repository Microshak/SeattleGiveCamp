"""Shared roster behaviour for PRD 42.

Two screens, one set of rules: the field a cell may edit, the values it accepts,
the CSV import mapping and the dry-run diff.  Routes call these functions; the
Mongo access lives in ``app.roster_stores`` and ``sgc.repo``.
"""

from __future__ import annotations

import csv
import io
import math
import re
from dataclasses import dataclass
from html import escape
from typing import Any, Callable, Mapping, Optional, Sequence
from urllib.parse import urlencode

from markupsafe import Markup

from sgc.enums import PEOPLE_ROLES
from sgc.normalize import normalize_email

PER_PAGE = 100
MAX_CSV_BYTES = 5 * 1024 * 1024

#: The IRS export's three filing states, as stored in ``attributes.irs_status``.
IRS_STATUSES = ("Active", "Delinquent", "Merged")

FIRST_LAST = "__first_last__"

VOLUNTEER_FIELDS = ("name", "email", "first_year", "stage")
NONPROFIT_FIELDS = ("name", "city", "email", "irs_status")


class FieldError(ValueError):
    """A cell value the schema or the importer cannot accept."""


@dataclass(frozen=True)
class FieldSpec:
    """One editable roster cell."""

    name: str
    label: str
    kind: str = "text"
    options: tuple[str, ...] = ()
    required: bool = False


VOLUNTEER_SPECS: dict[str, FieldSpec] = {
    "name": FieldSpec("name", "Name", required=True),
    "email": FieldSpec("email", "Email", "email"),
    "first_year": FieldSpec("first_year", "First year", "year"),
    "stage": FieldSpec("stage", "Stage", "select", PEOPLE_ROLES),
}

NONPROFIT_SPECS: dict[str, FieldSpec] = {
    "name": FieldSpec("name", "Organization", required=True),
    "city": FieldSpec("city", "City"),
    "email": FieldSpec("email", "Email", "email"),
    "irs_status": FieldSpec("irs_status", "IRS status", "select", IRS_STATUSES),
}


def specs_for(kind: str) -> dict[str, FieldSpec]:
    return VOLUNTEER_SPECS if kind == "volunteer" else NONPROFIT_SPECS


def clean_field(kind: str, field_name: str, raw: Any) -> Any:
    """Validate one cell and return the value the repository should store.

    ``CellError`` (a ``ValueError``) is raised for anything the schema would
    reject; the route turns that into 422.
    """
    spec = specs_for(kind).get(field_name)
    if spec is None:
        raise FieldError(f"unknown {kind} field: {field_name!r}")
    text = "" if raw is None else str(raw).strip()
    if spec.required and not text:
        raise FieldError(f"{spec.label} cannot be empty")
    if spec.kind == "email":
        if not text:
            return ""
        normalized = normalize_email(text)
        if not normalized:
            raise FieldError(f"{text!r} is not a valid email address")
        return normalized
    if spec.kind == "year":
        if not text:
            return None
        try:
            year = int(text)
        except ValueError:
            raise FieldError(f"{text!r} is not a four-digit year") from None
        if not 1900 <= year <= 2100:
            raise FieldError(f"{year} is not a plausible first year")
        return year
    if spec.kind == "select":
        if not text:
            if spec.required:
                raise FieldError(f"{spec.label} cannot be empty")
            return ""
        canonical = {option.lower(): option for option in spec.options}
        if text.lower() not in canonical:
            allowed = ", ".join(option.replace("_", " ") for option in spec.options)
            raise FieldError(f"{text!r} is not a valid {spec.label.lower()}; use {allowed}")
        return canonical[text.lower()]
    if len(text) > 200:
        raise FieldError(f"{spec.label} is too long (200 characters maximum)")
    return text


# ---------------------------------------------------------------------------
# Page state and URLs
# ---------------------------------------------------------------------------


def query_url(request: Any, **overrides: Any) -> str:
    """The current URL with query keys replaced; ``None`` removes a key."""
    pairs: list[tuple[str, str]] = []
    for key, value in request.query_params.multi_items():
        if key in overrides:
            continue
        pairs.append((key, str(value)))
    for key, value in overrides.items():
        if value is not None:
            pairs.append((key, str(value)))
    query = urlencode(pairs)
    return request.url.path + (f"?{query}" if query else "")


def page_state(
    request: Any, *, total: int, page: int, per_page: int = PER_PAGE
) -> dict[str, Any]:
    """Paging numbers and prev/next links that keep the current filters."""
    pages = max(1, math.ceil(total / per_page)) if total else 1
    page = max(1, min(int(page or 1), pages))
    first = (page - 1) * per_page + 1 if total else 0
    last = min(page * per_page, total)
    return {
        "page": page,
        "pages": pages,
        "first": first,
        "last": last,
        "prev_url": query_url(request, page=page - 1) if page > 1 else None,
        "next_url": query_url(request, page=page + 1) if page < pages else None,
        "page_url": query_url(request, page=page),
    }


def current_url(request: Any) -> str:
    """A relative URL for the current request, safe for a form's ``next``."""
    query = request.url.query
    return request.url.path + (f"?{query}" if query else "")


def safe_next(value: Any, default: str) -> str:
    """Only local paths are accepted as a post-edit redirect target."""
    text = str(value or "").strip()
    if text.startswith("/") and not text.startswith("//"):
        if "\r" not in text and "\n" not in text:
            return text
    return default


def with_param(url: str, key: str, value: str) -> str:
    separator = "&" if "?" in url else "?"
    return f"{url}{separator}{urlencode({key: value})}"


# ---------------------------------------------------------------------------
# CSV import: parse, map, diff, apply
# ---------------------------------------------------------------------------


def parse_csv(text: str) -> tuple[list[str], list[list[str]]]:
    """Return the header row and non-blank data rows from a CSV string."""
    if not text.strip():
        raise FieldError("The file is empty")
    reader = csv.reader(io.StringIO(text))
    try:
        rows = list(reader)
    except csv.Error as exc:
        raise FieldError(f"The file is not valid CSV: {exc}") from None
    if not rows:
        raise FieldError("The file has no header row")
    headers = [header.strip() for header in rows[0]]
    if not any(headers):
        raise FieldError("The header row is empty")
    body: list[list[str]] = []
    for row in rows[1:]:
        if not any(cell.strip() for cell in row):
            continue
        body.append([cell.strip() for cell in row])
    if not body:
        raise FieldError("The file has a header but no rows")
    return headers, body


def _norm_header(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def _header_index(headers: Sequence[str], *names: str) -> Optional[int]:
    wanted = {_norm_header(name) for name in names}
    for index, header in enumerate(headers):
        if _norm_header(header) in wanted:
            return index
    return None


def detect_mapping(kind: str, headers: Sequence[str]) -> dict[str, str]:
    """Guess the column map from the header row, for the confirm screen."""
    mapping: dict[str, str] = {}
    name_index = _header_index(headers, "name", "full name", "organization")
    first_index = _header_index(headers, "first name", "firstname", "given name")
    last_index = _header_index(headers, "last name", "lastname", "surname")
    if name_index is not None:
        mapping["name"] = str(name_index)
    elif first_index is not None:
        mapping["name"] = FIRST_LAST
    if kind == "volunteer":
        email_index = _header_index(headers, "email", "e mail", "email address")
        year_index = _header_index(headers, "first year", "year")
        stage_index = _header_index(headers, "stage", "role", "roles")
        if email_index is not None:
            mapping["email"] = str(email_index)
        if year_index is not None:
            mapping["first_year"] = str(year_index)
        if stage_index is not None:
            mapping["stage"] = str(stage_index)
    else:
        email_index = _header_index(headers, "email", "e mail", "email address")
        city_index = _header_index(headers, "city", "town")
        irs_index = _header_index(headers, "irs status", "irs", "status")
        if email_index is not None:
            mapping["email"] = str(email_index)
        if city_index is not None:
            mapping["city"] = str(city_index)
        if irs_index is not None:
            mapping["irs_status"] = str(irs_index)
    # ``first``/``last`` are only needed by the extraction step.
    if mapping.get("name") == FIRST_LAST and last_index is None:
        mapping.pop("name")
    return mapping


def mapping_fields(kind: str) -> tuple[tuple[str, str], ...]:
    specs = specs_for(kind)
    return tuple((name, spec.label) for name, spec in specs.items())


def column_choices(headers: Sequence[str]) -> list[tuple[str, str]]:
    """The values a mapping select can offer: columns plus a joined name."""
    choices = [(str(index), header or f"column {index + 1}") for index, header in enumerate(headers)]
    choices.append((FIRST_LAST, "First name + Last name"))
    return choices


def _cell(row: Sequence[str], index: int) -> str:
    return row[index].strip() if 0 <= index < len(row) else ""


def extract_records(
    kind: str,
    headers: Sequence[str],
    rows: Sequence[Sequence[str]],
    mapping: Mapping[str, str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Apply the column map and return (records, row errors)."""
    records: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    first_index = _header_index(headers, "first name", "firstname", "given name")
    last_index = _header_index(headers, "last name", "lastname", "surname")

    def value(row: Sequence[str], key: str) -> str:
        source = str(mapping.get(key) or "")
        if not source:
            return ""
        if source == FIRST_LAST:
            first = _cell(row, first_index) if first_index is not None else ""
            last = _cell(row, last_index) if last_index is not None else ""
            return f"{first} {last}".strip()
        try:
            return _cell(row, int(source))
        except (TypeError, ValueError):
            return ""

    for offset, row in enumerate(rows):
        row_number = offset + 2
        raw = {key: value(row, key) for key in specs_for(kind)}
        record: dict[str, Any] = {"row": row_number}
        row_errors: list[str] = []
        for key, spec in specs_for(kind).items():
            incoming = raw.get(key, "")
            if not incoming:
                # Name is the only required import field; the rest may be
                # absent from a CSV and stay as they are on an existing row.
                record[key] = None if spec.kind == "year" else ""
                if spec.name == "name":
                    row_errors.append("Name cannot be empty")
                continue
            try:
                record[key] = clean_field(kind, key, incoming)
            except FieldError as exc:
                row_errors.append(str(exc))
                record[key] = "" if spec.kind != "year" else None
        if row_errors:
            record["error"] = "; ".join(row_errors)
            errors.append(record)
        else:
            records.append(record)
    return records, errors


def changed_fields(
    kind: str, existing: Mapping[str, Any], record: Mapping[str, Any]
) -> list[str]:
    """The mapped fields whose incoming value differs from the stored row."""
    changes: list[str] = []
    for key in ("name", "email", "city", "irs_status"):
        incoming = str(record.get(key) or "").strip()
        if incoming and incoming != str(existing.get(key) or "").strip():
            changes.append(key)
    incoming_year = record.get("first_year")
    if incoming_year not in (None, ""):
        if int(incoming_year) != existing.get("first_year"):
            changes.append("first_year")
    if kind == "volunteer":
        stage = str(record.get("stage") or "").strip()
        if stage and stage not in (existing.get("roles") or []):
            changes.append("stage")
    return changes


def preview_import(
    kind: str,
    records: Sequence[Mapping[str, Any]],
    finder: Callable[..., Optional[Mapping[str, Any]]],
) -> dict[str, Any]:
    """Compare every row with the roster without writing anything."""
    new_rows: list[dict[str, Any]] = []
    updates: list[dict[str, Any]] = []
    duplicate = 0
    for record in records:
        existing = finder(
            name=record.get("name"), email=record.get("email")
        )
        if existing is None:
            new_rows.append(dict(record))
            continue
        changes = changed_fields(kind, existing, record)
        if changes:
            updates.append(
                {
                    "row": record["row"],
                    "name": record.get("name") or existing.get("name") or "",
                    "changes": changes,
                    "id": existing.get("id"),
                }
            )
        else:
            duplicate += 1
    return {
        "new": new_rows,
        "updates": updates,
        "duplicate": duplicate,
        "new_count": len(new_rows),
        "updated_count": len(updates),
    }


# ---------------------------------------------------------------------------
# Markdown preview for the nonprofit notes page
# ---------------------------------------------------------------------------

_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+|/[^)\s]*)\)")
_CODE = re.compile(r"`([^`]+)`")
_BOLD = re.compile(r"\*\*([^*]+)\*\*")
_ITALIC = re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)")


def _inline(text: str) -> str:
    text = _CODE.sub(r"<code>\1</code>", text)
    text = _BOLD.sub(r"<strong>\1</strong>", text)
    text = _ITALIC.sub(r"<em>\1</em>", text)
    return _LINK.sub(r'<a href="\2">\1</a>', text)


def render_markdown(text: str) -> Markup:
    """A deliberately small, escaped Markdown subset for the notes preview.

    Supports headings, paragraphs, ordered/unordered lists, blockquotes and
    inline code/bold/italic/links.  Raw HTML in the source is escaped, never
    rendered.
    """
    lines = escape(text or "").replace("\r\n", "\n").split("\n")
    out: list[str] = []
    paragraph: list[str] = []
    list_kind: Optional[str] = None
    quote: list[str] = []

    def flush_paragraph() -> None:
        if paragraph:
            out.append(f"<p>{_inline(' '.join(paragraph))}</p>")
            paragraph.clear()

    def flush_list() -> None:
        nonlocal list_kind
        if list_kind:
            out.append(f"</{list_kind}>")
            list_kind = None

    def flush_quote() -> None:
        if quote:
            out.append(f"<blockquote>{' '.join(quote)}</blockquote>")
            quote.clear()

    for line in lines:
        stripped = line.strip()
        if not stripped:
            flush_paragraph()
            flush_list()
            flush_quote()
            continue
        heading = re.match(r"^(#{1,3})\s+(.*)$", stripped)
        if heading:
            flush_paragraph()
            flush_list()
            flush_quote()
            level = len(heading.group(1))
            out.append(f"<h{level}>{_inline(heading.group(2))}</h{level}>")
            continue
        if stripped.startswith("&gt;"):
            flush_paragraph()
            flush_list()
            quote.append(_inline(stripped[4:].strip()))
            continue
        unordered = re.match(r"^[-*]\s+(.*)$", stripped)
        ordered = re.match(r"^\d+\.\s+(.*)$", stripped)
        if unordered or ordered:
            flush_paragraph()
            flush_quote()
            wanted = "ul" if unordered else "ol"
            if list_kind != wanted:
                flush_list()
                out.append(f"<{wanted}>")
                list_kind = wanted
            item = (unordered or ordered).group(1)
            out.append(f"<li>{_inline(item)}</li>")
            continue
        flush_list()
        flush_quote()
        paragraph.append(_inline(stripped))
    flush_paragraph()
    flush_list()
    flush_quote()
    return Markup("\n".join(out))
