"""Nonprofit roster and provenance notes (PRD 42).

Same five roster routes as the volunteers screen, backed by ``organizations``.
The notes page is markdown stored under the ``nonprofit_notes`` settings key;
an install with no notes shows an honest empty page rather than sample prose.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.roster_stores import (
    NotesStore,
    OrganizationsStore,
    get_notes_store,
    get_organizations_store,
)
from app.rosters import (
    IRS_STATUSES,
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
    render_markdown,
    safe_next,
    specs_for,
    with_param,
)
from app.templating import templates

router = APIRouter()

CELL_HEADER = "x-roster-cell"
CELL_HEADER_VALUE = "1"

EMPTY_STATS = {
    "total": 0,
    "wa": 0,
    "or": 0,
    "contacted": 0,
    "not_contacted": 0,
    "sends": 0,
    "irs": {"Active": 0, "Delinquent": 0, "Merged": 0},
}

SORT_FIELDS = ("name", "city", "email", "irs", "stage")


def _int(value: Any, default: int) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _cell(row: dict[str, Any], field_name: str, url: str, next_url: str) -> str:
    spec = specs_for("nonprofit")[field_name]
    options = spec.options
    if field_name == "irs_status":
        options = ("",) + tuple(IRS_STATUSES)
    return str(
        templates.env.get_template("partials/cell.html").module.cell(
            url,
            next_url,
            field_name,
            row.get(field_name, ""),
            spec.label,
            spec.kind,
            options,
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
            "back_url": "/nonprofits",
            "back_label": "the nonprofit roster",
            "active_nav": "nonprofits.roster",
            "crumbs": ["Nonprofits", "Roster"],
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


@router.get("/nonprofits", response_class=HTMLResponse)
def roster(
    request: Request,
    q: str = "",
    state: str = "",
    irs: str = "",
    stage: str = "",
    contacted: str = "",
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
    store: OrganizationsStore = Depends(get_organizations_store),
) -> HTMLResponse:
    """Render one page of the nonprofit roster."""
    sort = sort if sort in SORT_FIELDS else "name"
    direction = direction if direction in ("asc", "desc") else "asc"
    page_value = max(1, _int(page, 1))
    contacted_value: Optional[bool] = None
    if contacted in ("1", "true", "yes"):
        contacted_value = True
    elif contacted in ("0", "false", "no"):
        contacted_value = False

    stats: dict[str, Any] = dict(EMPTY_STATS)
    items: list[dict[str, Any]] = []
    total = 0
    data_error: Optional[str] = None
    try:
        stats = store.stats()
        items, total = store.list(
            q=q,
            state=state,
            irs_status=irs,
            stage=stage,
            contacted=contacted_value,
            sort=sort,
            direction=direction,
            page=page_value,
            per_page=PER_PAGE,
        )
        state_info = page_state(
            request, total=total, page=page_value, per_page=PER_PAGE
        )
        if state_info["page"] != page_value:
            page_value = state_info["page"]
            items, total = store.list(
                q=q,
                state=state,
                irs_status=irs,
                stage=stage,
                contacted=contacted_value,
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
        items, total = [], 0
    state_info = page_state(
        request, total=total, page=page_value, per_page=PER_PAGE
    )

    if data_error:
        empty_message = (
            "The roster cannot be read while MongoDB is unreachable. The empty "
            "state here is not a claim that there are no nonprofits."
        )
    elif total == 0:
        empty_message = (
            "No nonprofits on the roster yet. Import a CSV or add one by hand."
        )
    else:
        empty_message = "No rows match these filters. Clear them to see the roster."

    return templates.TemplateResponse(
        request,
        "nonprofits/roster.html",
        {
            "items": items,
            "total": total,
            "stats": stats,
            "q": q,
            "state_filter": state,
            "irs": irs,
            "stage": stage,
            "contacted": contacted,
            "sort": sort,
            "direction": direction,
            "sort_links": _sort_links(request, sort, direction),
            "state": state_info,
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
            "irs_statuses": IRS_STATUSES,
            "active_nav": "nonprofits.roster",
            "crumbs": ["Nonprofits", "Roster"],
        },
    )


@router.post("/nonprofits/{org_id}/field", response_class=HTMLResponse)
@router.patch("/nonprofits/{org_id}/field", response_class=HTMLResponse)
async def update_field(
    request: Request,
    org_id: str,
    store: OrganizationsStore = Depends(get_organizations_store),
) -> Response:
    """Update one cell and return it, or redirect for a no-JavaScript form."""
    form = await request.form()
    field_name = str(form.get("field") or "")
    next_url = safe_next(form.get("next"), "/nonprofits")
    wants_cell = (
        request.method == "PATCH"
        or request.headers.get(CELL_HEADER) == CELL_HEADER_VALUE
    )

    try:
        value = clean_field("nonprofit", field_name, form.get("value"))
    except FieldError as exc:
        row = store.get(org_id)
        if wants_cell and field_name in specs_for("nonprofit") and row is not None:
            return HTMLResponse(
                _cell(row, field_name, f"/nonprofits/{org_id}/field", next_url),
                status_code=422,
            )
        return _error_page(request, str(exc))

    row = store.get(org_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Nonprofit not found")
    updated = store.update(org_id, field_name, value)
    if updated is None:
        raise HTTPException(status_code=404, detail="Nonprofit not found")
    if wants_cell:
        return HTMLResponse(
            _cell(updated, field_name, f"/nonprofits/{org_id}/field", next_url)
        )
    return RedirectResponse(
        url=with_param(next_url, "saved", field_name), status_code=303
    )


@router.post("/nonprofits", response_class=HTMLResponse)
async def add_org(
    request: Request,
    store: OrganizationsStore = Depends(get_organizations_store),
) -> Response:
    """Add one nonprofit from the empty row at the bottom of the table."""
    form = await request.form()
    try:
        name = clean_field("nonprofit", "name", form.get("name"))
        city = clean_field("nonprofit", "city", form.get("city"))
        email = clean_field("nonprofit", "email", form.get("email"))
        irs_status = clean_field(
            "nonprofit", "irs_status", form.get("irs_status")
        )
    except FieldError as exc:
        return _error_page(request, str(exc))
    store.add(name=name, city=city, email=email, irs_status=irs_status)
    return RedirectResponse(url="/nonprofits?saved=added", status_code=303)


def _upload_context(request: Request, *, error: Optional[str] = None) -> dict[str, Any]:
    return {
        "mode": "upload",
        "action": "/nonprofits/import",
        "roster_label": "nonprofit",
        "roster_path": "/nonprofits",
        "error": error,
        "active_nav": "nonprofits.roster",
        "crumbs": ["Nonprofits", "Import"],
    }


def _render_upload(
    request: Request, *, error: Optional[str] = None, status_code: int = 200
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "import.html",
        _upload_context(request, error=error),
        status_code=status_code,
    )


async def _import_form(
    request: Request,
) -> tuple[Optional[str], dict[str, str], Optional[str]]:
    form = await request.form()
    raw = form.get("raw")
    mapping = {
        key: str(form.get(f"map_{key}") or "")
        for key in specs_for("nonprofit")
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


@router.get("/nonprofits/import", response_class=HTMLResponse)
def import_screen(request: Request) -> HTMLResponse:
    """The upload form; nothing is read or written yet."""
    return _render_upload(request)


@router.post("/nonprofits/import", response_class=HTMLResponse)
async def import_preview(
    request: Request,
    store: OrganizationsStore = Depends(get_organizations_store),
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
        mapping = detect_mapping("nonprofit", headers)
    records, row_errors = extract_records("nonprofit", headers, rows, mapping)
    preview = preview_import("nonprofit", records, store.find_for_import)
    return templates.TemplateResponse(
        request,
        "import.html",
        {
            "mode": "preview",
            "action": "/nonprofits/import",
            "apply_action": "/nonprofits/import/apply",
            "roster_label": "nonprofit",
            "roster_path": "/nonprofits",
            "raw": text,
            "headers": headers,
            "columns": column_choices(headers),
            "mapping": mapping,
            "import_fields": mapping_fields("nonprofit"),
            "preview": preview,
            "row_errors": row_errors,
            "error": None,
            "active_nav": "nonprofits.roster",
            "crumbs": ["Nonprofits", "Import"],
        },
    )


@router.post("/nonprofits/import/apply")
async def import_apply(
    request: Request,
    store: OrganizationsStore = Depends(get_organizations_store),
) -> Response:
    """Write the rows the dry run accepted, then return to the roster."""
    form = await request.form()
    text = str(form.get("raw") or "")
    mapping = {
        key: str(form.get(f"map_{key}") or "")
        for key in specs_for("nonprofit")
    }
    if not text:
        return _render_upload(
            request, error="The import expired; upload it again.", status_code=400
        )
    try:
        headers, rows = parse_csv(text)
    except FieldError as exc:
        return _render_upload(request, error=str(exc), status_code=400)
    if not any(mapping.values()):
        mapping = detect_mapping("nonprofit", headers)
    records, row_errors = extract_records("nonprofit", headers, rows, mapping)
    counts = {"new": 0, "updated": 0, "duplicate": 0}
    for record in records:
        counts[store.apply_import(record)] += 1
    query = (
        f"imported=1&new={counts['new']}&updated={counts['updated']}"
        f"&duplicate={counts['duplicate']}&skipped={len(row_errors)}"
    )
    return RedirectResponse(url=f"/nonprofits?{query}", status_code=303)


@router.get("/nonprofits/{org_id}/delete", response_class=HTMLResponse)
def delete_confirm(
    request: Request,
    org_id: str,
    store: OrganizationsStore = Depends(get_organizations_store),
) -> Response:
    """Show exactly what references an organization before removing it."""
    row = store.get(org_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Nonprofit not found")
    references = store.references(org_id)
    return templates.TemplateResponse(
        request,
        "delete.html",
        {
            "row": row,
            "references": references,
            "kind": "organization",
            "kind_label": "nonprofit",
            "list_label": "roster",
            "action": f"/nonprofits/{org_id}/delete",
            "back_url": "/nonprofits",
            "active_nav": "nonprofits.roster",
            "crumbs": ["Nonprofits", "Roster", "Remove"],
        },
    )


@router.post("/nonprofits/{org_id}/delete")
@router.delete("/nonprofits/{org_id}")
def delete_org(
    request: Request,
    org_id: str,
    store: OrganizationsStore = Depends(get_organizations_store),
) -> Response:
    """Delete only the organization row; the outreach ledger keeps its rows."""
    if not store.delete(org_id):
        raise HTTPException(status_code=404, detail="Nonprofit not found")
    return RedirectResponse(url="/nonprofits?deleted=1", status_code=303)


@router.get("/nonprofits/notes", response_class=HTMLResponse)
def notes(
    request: Request,
    saved: str = "",
    store: NotesStore = Depends(get_notes_store),
) -> HTMLResponse:
    """Provenance notes: markdown from ``settings.nonprofit_notes``."""
    content = ""
    sources: dict[str, int] = {"organizations": 0, "sends": 0, "forms": 0}
    data_error: Optional[str] = None
    try:
        content = store.get()
        sources = store.sources()
    except Exception:
        data_error = (
            "MongoDB is not reachable from this console right now, so the notes "
            "cannot be read. Nothing was changed."
        )
    return templates.TemplateResponse(
        request,
        "nonprofits/notes.html",
        {
            "content": content,
            "preview": render_markdown(content),
            "has_notes": bool(content.strip()),
            "sources": sources,
            "saved": bool(saved),
            "data_error": data_error,
            "active_nav": "nonprofits.notes",
            "crumbs": ["Nonprofits", "Notes"],
        },
    )


@router.post("/nonprofits/notes", response_class=HTMLResponse)
async def save_notes(
    request: Request,
    store: NotesStore = Depends(get_notes_store),
) -> Response:
    """Store the markdown page; the database is the only copy."""
    form = await request.form()
    content = str(form.get("value") or "")
    try:
        store.save(content)
    except Exception:
        return templates.TemplateResponse(
            request,
            "nonprofits/notes.html",
            {
                "content": content,
                "preview": render_markdown(content),
                "has_notes": bool(content.strip()),
                "sources": {"organizations": 0, "sends": 0, "forms": 0},
                "saved": False,
                "data_error": "The notes could not be saved. Nothing was changed.",
                "active_nav": "nonprofits.notes",
                "crumbs": ["Nonprofits", "Notes"],
            },
            status_code=500,
        )
    return RedirectResponse(url="/nonprofits/notes?saved=1", status_code=303)
