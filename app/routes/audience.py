"""Campaign audience writes (PRD 44).

Five POST endpoints, one per verb in the PRD.  The four mutation paths (add,
remove, field edit, import apply) write ``campaign.members[]`` and the durable
list record and record one ``runs`` row; the CSV dry run writes nothing and only
renders the diff.  Nothing here sends mail, touches the roster except the
explicit inline-name and inline-email edits, or creates a roster row from a CSV.

With JavaScript (``app/static/console.js``) a field edit returns the replacement
``<td>`` and add/remove return the refreshed audience panel; without it the same
forms POST and redirect.  Both paths are the same route.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.campaign_stores import AudienceError, CampaignStore, get_campaign_store
from app.rosters import safe_next
from app.templating import templates
from sgc import pipeline
from sgc.repo.campaigns import CampaignError

router = APIRouter()

CRUMBS = ["Volunteers", "Campaigns"]

CELL_HEADER = "x-roster-cell"
CELL_HEADER_VALUE = "1"
AUDIENCE_HEADER = "x-audience"
AUDIENCE_HEADER_VALUE = "1"

CELL_LABELS = {"name": "Name", "email": "Email"}
CELL_KINDS = {"name": "text", "email": "email"}


def _wants_fragment(request: Request) -> bool:
    return request.headers.get(AUDIENCE_HEADER) == AUDIENCE_HEADER_VALUE


def _wants_cell(request: Request) -> bool:
    return request.headers.get(CELL_HEADER) == CELL_HEADER_VALUE


def _back(slug: str) -> str:
    return f"/volunteers/campaigns/{slug}"


def _error_response(
    request: Request, slug: str, exc: Exception, *, status_code: int = 422
) -> Response:
    """The styled "not saved" page, never a traceback or a JSON blob."""
    message = str(exc) or "The change was refused."
    return templates.TemplateResponse(
        request,
        "errors/campaign.html",
        {
            "message": message,
            "back_url": _back(slug),
            "back_label": "the campaign",
            "active_nav": "volunteers.campaigns",
            "crumbs": CRUMBS,
        },
        status_code=status_code,
    )


def _member_cell(slug: str, member: dict[str, Any], field_name: str) -> str:
    return str(
        templates.env.get_template("partials/cell.html").module.cell(
            f"/campaigns/{slug}/audience/member/{member.get('id')}/field",
            f"{_back(slug)}?audience=saved",
            field_name,
            member.get(field_name, ""),
            CELL_LABELS[field_name],
            CELL_KINDS[field_name],
        )
    )


def _find_row(view: dict[str, Any], member_id: str) -> Optional[dict[str, Any]]:
    for row in view.get("rows") or []:
        if str(row.get("id")) == str(member_id):
            return row
    return None


def _render_audience(
    request: Request, slug: str, view: dict[str, Any]
) -> HTMLResponse:
    return templates.TemplateResponse(
        request, "campaigns/_audience.html", {"audience": view}
    )


def _render_detail(
    request: Request,
    slug: str,
    store: CampaignStore,
    audience: dict[str, Any],
    *,
    status_code: int = 200,
) -> HTMLResponse:
    """Render Tab 1 inside the full detail shell (the CSV dry-run path)."""
    campaign = store.get(slug)
    template_view = store.template_view(slug, audience=audience)
    return templates.TemplateResponse(
        request,
        "campaigns/detail.html",
        {
            "campaign": campaign,
            "references": store.references(slug),
            "audience": audience,
            "template_view": template_view,
            "delivery": pipeline.delivery_view(campaign, audience, template_view),
            "queue": store.queue_view(slug, audience=audience),
            "active_tab": "1",
            "template_event": "",
            "delivery_event": "",
            "state_event": "",
            "created": False,
            "duplicated": False,
            "renamed": False,
            "audience_event": "",
            "imported": False,
            "import_counts": {"new": 0, "already": 0, "unknown": 0, "duplicate": 0},
            "active_nav": "volunteers.campaigns",
            "crumbs": [*CRUMBS, str(campaign.get("name") or slug)],
        },
        status_code=status_code,
    )


# ---------------------------------------------------------------------------
# POST /campaigns/{slug}/audience/add
# ---------------------------------------------------------------------------


@router.post("/campaigns/{slug}/audience/add", response_class=HTMLResponse)
async def add_member(
    request: Request,
    slug: str,
    store: CampaignStore = Depends(get_campaign_store),
) -> Response:
    """Add one existing roster row to the campaign's list."""
    form = await request.form()
    try:
        view = store.audience_add(
            slug,
            kind=str(form.get("kind") or "person"),
            member_id=str(form.get("member_id") or form.get("id") or ""),
            name=str(form.get("name") or ""),
            email=str(form.get("email") or ""),
            org_kind=str(form.get("org_kind") or ""),
        )
    except AudienceError as exc:
        return _error_response(request, slug, exc, status_code=exc.http_status)
    except CampaignError as exc:
        if exc.code == "not_found":
            raise HTTPException(status_code=404, detail="Campaign not found") from None
        return _error_response(request, slug, exc, status_code=exc.http_status)
    if _wants_fragment(request):
        return _render_audience(request, slug, view)
    return RedirectResponse(url=f"{_back(slug)}?audience=added", status_code=303)


# ---------------------------------------------------------------------------
# POST /campaigns/{slug}/audience/remove
# ---------------------------------------------------------------------------


@router.post("/campaigns/{slug}/audience/remove", response_class=HTMLResponse)
async def remove_members(
    request: Request,
    slug: str,
    store: CampaignStore = Depends(get_campaign_store),
) -> Response:
    """Remove selected rows from the list; the roster rows stay."""
    form = await request.form()
    try:
        view = store.audience_remove(slug, form.getlist("ids"))
    except AudienceError as exc:
        return _error_response(request, slug, exc, status_code=exc.http_status)
    except CampaignError as exc:
        if exc.code == "not_found":
            raise HTTPException(status_code=404, detail="Campaign not found") from None
        return _error_response(request, slug, exc, status_code=exc.http_status)
    if _wants_fragment(request):
        return _render_audience(request, slug, view)
    return RedirectResponse(url=f"{_back(slug)}?audience=removed", status_code=303)


# ---------------------------------------------------------------------------
# POST /campaigns/{slug}/audience/member/{member_id}/field
# ---------------------------------------------------------------------------


@router.post(
    "/campaigns/{slug}/audience/member/{member_id}/field",
    response_class=HTMLResponse,
)
async def update_member_field(
    request: Request,
    slug: str,
    member_id: str,
    store: CampaignStore = Depends(get_campaign_store),
) -> Response:
    """Edit one roster cell in place and return it, or redirect without JS."""
    form = await request.form()
    field_name = str(form.get("field") or "")
    next_url = safe_next(form.get("next"), _back(slug))
    try:
        member = store.audience_update_field(
            slug, member_id, field_name, form.get("value")
        )
    except AudienceError as exc:
        if _wants_cell(request) and field_name in CELL_LABELS:
            try:
                view = store.audience(slug)
            except CampaignError:
                raise HTTPException(
                    status_code=404, detail="Campaign not found"
                ) from None
            old = _find_row(view, member_id)
            if old is not None:
                return HTMLResponse(
                    _member_cell(slug, old, field_name), status_code=422
                )
        return _error_response(request, slug, exc, status_code=exc.http_status)
    except CampaignError as exc:
        if exc.code == "not_found":
            raise HTTPException(status_code=404, detail="Campaign not found") from None
        return _error_response(request, slug, exc, status_code=exc.http_status)
    if _wants_cell(request):
        return HTMLResponse(_member_cell(slug, member, field_name))
    return RedirectResponse(url=next_url, status_code=303)


# ---------------------------------------------------------------------------
# POST /campaigns/{slug}/audience/from-import  (dry run)
# ---------------------------------------------------------------------------


@router.post("/campaigns/{slug}/audience/from-import", response_class=HTMLResponse)
async def import_preview(
    request: Request,
    slug: str,
    store: CampaignStore = Depends(get_campaign_store),
) -> Response:
    """Upload a CSV and show the dry-run diff.  Writes nothing."""
    form = await request.form()
    text = str(form.get("raw") or "")
    if not text:
        upload = form.get("file")
        if upload is None or not getattr(upload, "filename", ""):
            return _error_response(
                request,
                slug,
                AudienceError("invalid_import", "Choose a CSV file to import."),
                status_code=400,
            )
        payload = await upload.read()
        try:
            text = payload.decode("utf-8-sig")
        except UnicodeDecodeError:
            return _error_response(
                request,
                slug,
                AudienceError("invalid_import", "The file is not UTF-8 text."),
                status_code=400,
            )
    if not text.strip():
        return _error_response(
            request,
            slug,
            AudienceError("invalid_import", "The file is empty."),
            status_code=400,
        )
    try:
        audience = store.audience_import_preview(slug, text)
    except AudienceError as exc:
        return _error_response(request, slug, exc, status_code=exc.http_status)
    except CampaignError as exc:
        if exc.code == "not_found":
            raise HTTPException(status_code=404, detail="Campaign not found") from None
        return _error_response(request, slug, exc, status_code=exc.http_status)
    return _render_detail(request, slug, store, audience)


# ---------------------------------------------------------------------------
# POST /campaigns/{slug}/audience/from-import/apply
# ---------------------------------------------------------------------------


@router.post(
    "/campaigns/{slug}/audience/from-import/apply", response_class=HTMLResponse
)
async def import_apply(
    request: Request,
    slug: str,
    store: CampaignStore = Depends(get_campaign_store),
) -> Response:
    """Write the rows the dry run marked new, then return to Tab 1."""
    form = await request.form()
    text = str(form.get("raw") or "")
    try:
        audience = store.audience_import_apply(slug, text)
    except AudienceError as exc:
        return _error_response(request, slug, exc, status_code=exc.http_status)
    except CampaignError as exc:
        if exc.code == "not_found":
            raise HTTPException(status_code=404, detail="Campaign not found") from None
        return _error_response(request, slug, exc, status_code=exc.http_status)
    counts = audience.get("import_counts") or {}
    query = "&".join(
        [
            "imported=1",
            f"new={int(counts.get('new') or 0)}",
            f"already={int(counts.get('already') or 0)}",
            f"unknown={int(counts.get('unknown') or 0)}",
            f"duplicate={int(counts.get('duplicate') or 0)}",
        ]
    )
    return RedirectResponse(url=f"{_back(slug)}?{query}", status_code=303)
