"""Volunteers roster (PRD 42).

The list is server-rendered and server-paged.  A cell edit is a normal POST;
with JavaScript it returns the replacement ``<td>`` instead of redirecting.
CSV import is two steps: a dry run that reads, then Apply that writes.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.roster_stores import PeopleStore, get_people_store
from app.rosters import (
    MAX_CSV_BYTES,
    PER_PAGE,
    FieldError,
    clean_field,
    column_choices,
    current_url,
    detect_mapping,
    extract_records,
    mapping_fields,
    page_state,
    parse_csv,
    preview_import,
    query_url,
    safe_next,
    specs_for,
    with_param,
)
from app.templating import templates
from sgc import reporting

router = APIRouter()

CELL_HEADER = "x-roster-cell"
CELL_HEADER_VALUE = "1"

EMPTY_STATS = {
    "total": 0,
    "volunteers": 0,
    "alumni": 0,
    "missing_email": 0,
}

SORT_FIELDS = ("name", "email", "first_year", "stage")

#: ``ticket`` is a read-only filter (PRD 49 links here from the report).  The
#: URL carries a canonical ticket label or ``any``; the repository only ever
#: sees the whitelisted spellings from ``sgc.reporting``.
TICKET_ANY = "any"


def _ticket_filter(value: str) -> tuple[list[str], bool]:
    """Resolve a URL ticket filter to (stored spellings, any-ticket flag)."""
    text = str(value or "").strip()
    if not text:
        return [], False
    if text.lower() == TICKET_ANY:
        return [], True
    for spec in reporting.TICKET_TYPES:
        if text.lower() in {choice.lower() for choice in spec.choices}:
            return list(spec.choices), False
    return [], False


def _ticket_label(value: str) -> str:
    """The canonical label of the active ticket filter, or ``""``."""
    spellings, any_ticket = _ticket_filter(value)
    if any_ticket:
        return "any ticket type"
    for spec in reporting.TICKET_TYPES:
        if set(spellings) & set(spec.choices):
            return spec.label
    return ""


def _int(value: Any, default: int) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _cell(
    row: dict[str, Any],
    field_name: str,
    url: str,
    next_url: str,
) -> str:
    spec = specs_for("volunteer")[field_name]
    return str(
        templates.env.get_template("partials/cell.html").module.cell(
            url,
            next_url,
            field_name,
            row.get(field_name, ""),
            spec.label,
            spec.kind,
            spec.options,
        )
    )


def _error_page(
    request: Request, message: str, *, status_code: int = 422
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "errors/roster.html",
        {
            "message": message,
            "back_url": "/volunteers",
            "back_label": "the roster",
            "active_nav": "volunteers.roster",
            "crumbs": ["Volunteers", "Roster"],
        },
        status_code=status_code,
    )


def _sort_links(request: Request, sort: str, direction: str) -> dict[str, str]:
    links: dict[str, str] = {}
    for field_name in SORT_FIELDS:
        next_direction = "desc" if sort == field_name and direction == "asc" else "asc"
        links[field_name] = query_url(
            request, sort=field_name, dir=next_direction, page=None
        )
    return links


@router.get("/volunteers", response_class=HTMLResponse)
def roster(
    request: Request,
    q: str = "",
    stage: str = "",
    year: str = "",
    missing: str = "",
    ticket: str = "",
    sort: str = "name",
    direction: str = Query("asc", alias="dir"),
    page: str = "1",
    saved: str = "",
    imported: str = "",
    deleted: str = "",
    new: str = "0",
    updated: str = "0",
    duplicate: str = "0",
    skipped: str = "0",
    store: PeopleStore = Depends(get_people_store),
) -> HTMLResponse:
    """Render one page of the volunteer roster."""
    sort = sort if sort in SORT_FIELDS else "name"
    direction = direction if direction in ("asc", "desc") else "asc"
    year_value = _int(year, 0) or None
    missing_email = missing in ("1", "true", "on", "yes")
    ticket_values, ticket_any = _ticket_filter(ticket)
    page_value = max(1, _int(page, 1))

    stats: dict[str, int] = dict(EMPTY_STATS)
    items: list[dict[str, Any]] = []
    total = 0
    years: list[int] = []
    data_error: Optional[str] = None
    try:
        stats = store.stats()
        years = store.years()
        items, total = store.list(
            q=q,
            stage=stage,
            year=year_value,
            missing_email=missing_email,
            ticket=ticket_values,
            ticket_present=ticket_any,
            sort=sort,
            direction=direction,
            page=page_value,
            per_page=PER_PAGE,
        )
        state = page_state(request, total=total, page=page_value, per_page=PER_PAGE)
        if state["page"] != page_value:
            page_value = state["page"]
            items, total = store.list(
                q=q,
                stage=stage,
                year=year_value,
                missing_email=missing_email,
                ticket=ticket_values,
                ticket_present=ticket_any,
                sort=sort,
                direction=direction,
                page=page_value,
                per_page=PER_PAGE,
            )
    except Exception:
        data_error = (
            "MongoDB is not reachable from this console right now, so the roster "
            "is blank. Nothing was changed."
        )
        items, total, years = [], 0, []
    state = page_state(request, total=total, page=page_value, per_page=PER_PAGE)

    if data_error:
        empty_message = (
            "The roster cannot be read while MongoDB is unreachable. The empty "
            "state here is not a claim that there are no people."
        )
    elif total == 0:
        empty_message = (
            "No one on the roster yet. Import a CSV or add someone by hand."
        )
    else:
        empty_message = "No rows match these filters. Clear them to see the roster."

    return templates.TemplateResponse(
        request,
        "volunteers/roster.html",
        {
            "items": items,
            "total": total,
            "stats": stats,
            "years": years,
            "q": q,
            "stage": stage,
            "year": year_value,
            "missing_email": missing_email,
            "ticket": ticket,
            "ticket_label": _ticket_label(ticket),
            "ticket_options": [
                (spec.label, spec.label) for spec in reporting.TICKET_TYPES
            ],
            "sort": sort,
            "direction": direction,
            "sort_links": _sort_links(request, sort, direction),
            "state": state,
            "next_url": current_url(request),
            "saved": bool(saved),
            "imported": bool(imported),
            "deleted": bool(deleted),
            "import_counts": {
                "new": _int(new, 0),
                "updated": _int(updated, 0),
                "duplicate": _int(duplicate, 0),
                "skipped": _int(skipped, 0),
            },
            "data_error": data_error,
            "empty_message": empty_message,
            "stages": specs_for("volunteer")["stage"].options,
            "active_nav": "volunteers.roster",
            "crumbs": ["Volunteers", "Roster"],
        },
    )


@router.post("/volunteers/{person_id}/field", response_class=HTMLResponse)
@router.patch("/volunteers/{person_id}/field", response_class=HTMLResponse)
async def update_field(
    request: Request,
    person_id: str,
    store: PeopleStore = Depends(get_people_store),
) -> Response:
    """Update one cell and return it, or redirect for a no-JavaScript form."""
    form = await request.form()
    field_name = str(form.get("field") or "")
    next_url = safe_next(form.get("next"), "/volunteers")
    wants_cell = (
        request.method == "PATCH"
        or request.headers.get(CELL_HEADER) == CELL_HEADER_VALUE
    )

    try:
        value = clean_field("volunteer", field_name, form.get("value"))
    except FieldError as exc:
        row = store.get(person_id)
        if wants_cell and field_name in specs_for("volunteer") and row is not None:
            return HTMLResponse(
                _cell(row, field_name, f"/volunteers/{person_id}/field", next_url),
                status_code=422,
            )
        return _error_page(request, str(exc))

    row = store.get(person_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Person not found")
    updated = store.update(person_id, field_name, value)
    if updated is None:
        raise HTTPException(status_code=404, detail="Person not found")
    if wants_cell:
        return HTMLResponse(
            _cell(updated, field_name, f"/volunteers/{person_id}/field", next_url)
        )
    return RedirectResponse(
        url=with_param(next_url, "saved", field_name), status_code=303
    )


@router.post("/volunteers", response_class=HTMLResponse)
async def add_person(
    request: Request,
    store: PeopleStore = Depends(get_people_store),
) -> Response:
    """Add one person from the empty row at the bottom of the table."""
    form = await request.form()
    try:
        name = clean_field("volunteer", "name", form.get("name"))
        email = clean_field("volunteer", "email", form.get("email"))
        if not email:
            raise FieldError("Email cannot be empty")
        first_year = clean_field("volunteer", "first_year", form.get("first_year"))
        raw_stage = str(form.get("stage") or "").strip()
        stage = clean_field("volunteer", "stage", raw_stage) if raw_stage else ""
    except FieldError as exc:
        return _error_page(request, str(exc))
    store.add(name=name, email=email, first_year=first_year, stage=stage)
    return RedirectResponse(url="/volunteers?saved=added", status_code=303)


def _upload_context(request: Request, *, error: Optional[str] = None) -> dict[str, Any]:
    return {
        "mode": "upload",
        "action": "/volunteers/import",
        "roster_label": "volunteer",
        "roster_path": "/volunteers",
        "error": error,
        "active_nav": "volunteers.roster",
        "crumbs": ["Volunteers", "Import"],
    }


def _render_upload(
    request: Request, *, error: Optional[str] = None, status_code: int = 200
) -> HTMLResponse:
    return templates.TemplateResponse(
        request, "import.html", _upload_context(request, error=error), status_code=status_code
    )


async def _import_form(
    request: Request,
) -> tuple[Optional[str], dict[str, str], Optional[str]]:
    """Return (csv text, column map, error) from an upload or a re-check."""
    form = await request.form()
    raw = form.get("raw")
    mapping = {
        key: str(form.get(f"map_{key}") or "")
        for key in specs_for("volunteer")
    }
    if raw is not None:
        return str(raw), mapping, None
    upload = form.get("file")
    if upload is None or not getattr(upload, "filename", ""):
        return None, mapping, "Choose a CSV file to import."
    payload = await upload.read()
    if len(payload) > MAX_CSV_BYTES:
        return None, mapping, "The file is larger than the 5 MB import limit."
    try:
        return payload.decode("utf-8-sig"), mapping, None
    except UnicodeDecodeError:
        return None, mapping, "The file is not UTF-8 text."


@router.get("/volunteers/import", response_class=HTMLResponse)
def import_screen(request: Request) -> HTMLResponse:
    """The upload form; nothing is read or written yet."""
    return _render_upload(request)


@router.post("/volunteers/import", response_class=HTMLResponse)
async def import_preview(
    request: Request,
    store: PeopleStore = Depends(get_people_store),
) -> HTMLResponse:
    """Map the columns and show the dry-run diff.  Never writes."""
    text, mapping, error = await _import_form(request)
    if error or text is None:
        return _render_upload(request, error=error, status_code=400)
    try:
        headers, rows = parse_csv(text)
    except FieldError as exc:
        return _render_upload(request, error=str(exc), status_code=400)
    if not any(mapping.values()):
        mapping = detect_mapping("volunteer", headers)
    records, row_errors = extract_records("volunteer", headers, rows, mapping)
    preview = preview_import("volunteer", records, store.find_for_import)
    return templates.TemplateResponse(
        request,
        "import.html",
        {
            "mode": "preview",
            "action": "/volunteers/import",
            "apply_action": "/volunteers/import/apply",
            "roster_label": "volunteer",
            "roster_path": "/volunteers",
            "raw": text,
            "headers": headers,
            "columns": column_choices(headers),
            "mapping": mapping,
            "import_fields": mapping_fields("volunteer"),
            "preview": preview,
            "row_errors": row_errors,
            "error": None,
            "active_nav": "volunteers.roster",
            "crumbs": ["Volunteers", "Import"],
        },
    )


@router.post("/volunteers/import/apply")
async def import_apply(
    request: Request,
    store: PeopleStore = Depends(get_people_store),
) -> Response:
    """Write the rows the dry run accepted, then return to the roster."""
    form = await request.form()
    text = str(form.get("raw") or "")
    mapping = {
        key: str(form.get(f"map_{key}") or "")
        for key in specs_for("volunteer")
    }
    if not text:
        return _render_upload(request, error="The import expired; upload it again.", status_code=400)
    try:
        headers, rows = parse_csv(text)
    except FieldError as exc:
        return _render_upload(request, error=str(exc), status_code=400)
    if not any(mapping.values()):
        mapping = detect_mapping("volunteer", headers)
    records, row_errors = extract_records("volunteer", headers, rows, mapping)
    counts = {"new": 0, "updated": 0, "duplicate": 0}
    for record in records:
        counts[store.apply_import(record)] += 1
    query = (
        f"imported=1&new={counts['new']}&updated={counts['updated']}"
        f"&duplicate={counts['duplicate']}&skipped={len(row_errors)}"
    )
    return RedirectResponse(url=f"/volunteers?{query}", status_code=303)


@router.get("/volunteers/{person_id}/delete", response_class=HTMLResponse)
def delete_confirm(
    request: Request,
    person_id: str,
    store: PeopleStore = Depends(get_people_store),
) -> Response:
    """Show exactly what references a person before removing them."""
    row = store.get(person_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Person not found")
    references = store.references(person_id)
    return templates.TemplateResponse(
        request,
        "delete.html",
        {
            "row": row,
            "references": references,
            "kind": "person",
            "kind_label": "volunteer",
            "list_label": "roster",
            "action": f"/volunteers/{person_id}/delete",
            "back_url": "/volunteers",
            "active_nav": "volunteers.roster",
            "crumbs": ["Volunteers", "Roster", "Remove"],
        },
    )


@router.post("/volunteers/{person_id}/delete")
@router.delete("/volunteers/{person_id}")
def delete_person(
    request: Request,
    person_id: str,
    store: PeopleStore = Depends(get_people_store),
) -> Response:
    """Delete only the person row; the outreach ledger keeps its rows."""
    if not store.delete(person_id):
        raise HTTPException(status_code=404, detail="Person not found")
    return RedirectResponse(url="/volunteers?deleted=1", status_code=303)
