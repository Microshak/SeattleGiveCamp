"""Campaigns: the object, its list screen and its four verbs (PRD 43).

A campaign binds a list, a template and a pace.  Creating, renaming,
duplicating and deleting are POSTs; every read is a GET.  Rename and delete go
through a confirmation page that shows the counts, because delete removes the
campaign's ``outreach`` rows with it.  Nothing here sends anything.

The four POST endpoints also answer JSON (``Accept: application/json``, a JSON
body, or ``?format=json``) so the assistant screen can call the same verbs.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from app.campaign_stores import (
    SECTION_KIND,
    CampaignError,
    CampaignStore,
    get_campaign_store,
)
from app.templating import templates
from sgc import pipeline

router = APIRouter()

CRUMBS = ["Volunteers", "Campaigns"]

#: The optional fields a JSON caller may set on create; the form sends the rest.
CREATE_OPTIONAL = (
    "list_id",
    "list_name",
    "template_id",
    "template_name",
    "delivery",
    "goal_amount",
    "sender",
    "audience",
    "email_defaults",
)


def _crumbs(*extra: str) -> list[str]:
    return [*CRUMBS, *extra]


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _wants_json(request: Request) -> bool:
    """True for an API caller, false for a browser form post."""
    if request.query_params.get("format") == "json":
        return True
    content_type = request.headers.get("content-type", "")
    if content_type.startswith("application/json"):
        return True
    accept = request.headers.get("accept", "")
    return "application/json" in accept and "text/html" not in accept


async def _payload(request: Request) -> dict[str, Any]:
    """Read a form or a JSON body into one plain dict."""
    content_type = request.headers.get("content-type", "")
    if content_type.startswith("application/json"):
        try:
            body = await request.json()
        except ValueError:
            return {}
        return dict(body) if isinstance(body, dict) else {}
    form = await request.form()
    return {key: str(value) for key, value in form.items()}


def _json_campaign(row: dict[str, Any]) -> dict[str, Any]:
    """The JSON-safe shape a caller (PRD 54) needs back."""
    return {
        "slug": str(row.get("slug") or ""),
        "name": str(row.get("name") or ""),
        "kind": str(row.get("kind") or ""),
        "status": str(row.get("status") or ""),
        "year": row.get("year"),
        "list_id": str(row.get("list_id") or ""),
        "list_name": str(row.get("list_name") or ""),
        "template_id": str(row.get("template_id") or ""),
        "template_name": str(row.get("template_name") or ""),
    }


def _error_response(
    request: Request,
    exc: CampaignError,
    *,
    back_url: str = "/volunteers/campaigns",
    back_label: str = "the campaigns",
) -> Response:
    """Render a campaign error as JSON or as the styled note page."""
    if _wants_json(request):
        return JSONResponse(
            {"error": str(exc), "code": exc.code}, status_code=exc.http_status
        )
    return templates.TemplateResponse(
        request,
        "errors/campaign.html",
        {
            "message": str(exc),
            "back_url": back_url,
            "back_label": back_label,
            "active_nav": "volunteers.campaigns",
            "crumbs": CRUMBS,
        },
        status_code=exc.http_status,
    )


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


@router.get("/volunteers/campaigns", response_class=HTMLResponse)
def campaign_list(
    request: Request,
    created: str = "",
    duplicated: str = "",
    renamed: str = "",
    deleted: str = "",
    store: CampaignStore = Depends(get_campaign_store),
) -> HTMLResponse:
    """Every campaign in the Volunteers section, each card one bound unit."""
    rows: list[dict[str, Any]] = []
    data_error: Optional[str] = None
    try:
        rows = store.list()
        stats = store.stats(rows)
    except Exception:
        stats = {"campaigns": 0, "queued": 0, "sent": 0}
        data_error = (
            "MongoDB is not reachable from this console right now, so the "
            "campaigns are blank. Nothing was changed."
        )
    return templates.TemplateResponse(
        request,
        "campaigns/list.html",
        {
            "campaigns": rows,
            "stats": stats,
            "data_error": data_error,
            "created": bool(created),
            "duplicated": bool(duplicated),
            "renamed": bool(renamed),
            "deleted": bool(deleted),
            "section_kind": SECTION_KIND,
            "active_nav": "volunteers.campaigns",
            "crumbs": CRUMBS,
        },
    )


@router.get("/volunteers/campaigns/{slug}", response_class=HTMLResponse)
def campaign_detail(
    request: Request,
    slug: str,
    created: str = "",
    duplicated: str = "",
    renamed: str = "",
    audience_event: str = Query("", alias="audience"),
    import_screen: str = Query("", alias="import"),
    imported: str = "",
    new: str = "0",
    already: str = "0",
    unknown: str = "0",
    duplicate: str = "0",
    tab: str = "1",
    template_event: str = Query("", alias="template"),
    delivery_event: str = Query("", alias="delivery"),
    state_event: str = Query("", alias="state"),
    draft_interval: str = Query("", alias="interval_seconds"),
    draft_window_start: str = Query("", alias="window_start"),
    draft_window_end: str = Query("", alias="window_end"),
    draft_start: str = Query("", alias="start_at"),
    store: CampaignStore = Depends(get_campaign_store),
) -> HTMLResponse:
    """The detail shell: audience, template, delivery and queue tabs."""
    try:
        campaign = store.get(slug)
        references = store.references(slug)
        audience = store.audience(slug)
        template_view = store.template_view(slug, audience=audience)
        if import_screen.strip().lower() in ("1", "true", "yes", "on"):
            audience["show_import"] = True
        overrides = {
            "interval_seconds": draft_interval,
            "window_start": draft_window_start,
            "window_end": draft_window_end,
            "start_at": draft_start,
        }
        has_overrides = any(str(value).strip() for value in overrides.values())
        delivery = pipeline.delivery_view(
            campaign,
            audience,
            template_view,
            overrides=overrides if has_overrides else None,
        )
        queue = store.queue_view(slug, audience=audience)
    except CampaignError as exc:
        if exc.code == "not_found":
            raise HTTPException(status_code=404, detail="Campaign not found") from None
        return _error_response(request, exc)
    except Exception:
        return templates.TemplateResponse(
            request,
            "errors/campaign.html",
            {
                "message": (
                    "The campaign cannot be read while MongoDB is unreachable. "
                    "Nothing was changed."
                ),
                "back_url": "/volunteers/campaigns",
                "back_label": "the campaigns",
                "active_nav": "volunteers.campaigns",
                "crumbs": CRUMBS,
            },
            status_code=503,
        )
    requested = str(tab).strip()
    if requested in ("1", "2", "3", "4"):
        active_tab = requested
    elif template_event:
        active_tab = "2"
    elif delivery_event or state_event or has_overrides:
        active_tab = "3"
    else:
        active_tab = "1"
    return templates.TemplateResponse(
        request,
        "campaigns/detail.html",
        {
            "campaign": campaign,
            "references": references,
            "audience": audience,
            "template_view": template_view,
            "delivery": delivery,
            "queue": queue,
            "active_tab": active_tab,
            "template_event": template_event,
            "delivery_event": delivery_event,
            "state_event": state_event,
            "created": bool(created),
            "duplicated": bool(duplicated),
            "renamed": bool(renamed),
            "audience_event": audience_event,
            "imported": bool(imported),
            "import_counts": {
                "new": _int(new, 0),
                "already": _int(already, 0),
                "unknown": _int(unknown, 0),
                "duplicate": _int(duplicate, 0),
            },
            "active_nav": "volunteers.campaigns",
            "crumbs": _crumbs(campaign["name"]),
        },
    )


@router.get("/volunteers/campaigns/{slug}/rename", response_class=HTMLResponse)
def rename_confirm(
    request: Request,
    slug: str,
    store: CampaignStore = Depends(get_campaign_store),
) -> Response:
    """Show the old name, the new name and what the rename will not touch."""
    try:
        references = store.references(slug)
    except CampaignError as exc:
        if exc.code == "not_found":
            raise HTTPException(status_code=404, detail="Campaign not found") from None
        return _error_response(request, exc)
    return templates.TemplateResponse(
        request,
        "campaigns/rename_confirm.html",
        {
            "slug": slug,
            "references": references,
            "campaign": references["campaign"],
            "active_nav": "volunteers.campaigns",
            "crumbs": _crumbs(str(references["campaign"].get("name") or slug), "Rename"),
        },
    )


@router.get("/volunteers/campaigns/{slug}/delete", response_class=HTMLResponse)
def delete_confirm(
    request: Request,
    slug: str,
    store: CampaignStore = Depends(get_campaign_store),
) -> Response:
    """Show exactly what goes away and what survives before deleting."""
    try:
        references = store.references(slug)
    except CampaignError as exc:
        if exc.code == "not_found":
            raise HTTPException(status_code=404, detail="Campaign not found") from None
        return _error_response(request, exc)
    return templates.TemplateResponse(
        request,
        "campaigns/delete_confirm.html",
        {
            "slug": slug,
            "references": references,
            "campaign": references["campaign"],
            "not_confirmed": False,
            "active_nav": "volunteers.campaigns",
            "crumbs": _crumbs(str(references["campaign"].get("name") or slug), "Delete"),
        },
    )


# ---------------------------------------------------------------------------
# The four verbs
# ---------------------------------------------------------------------------


@router.post("/campaigns", response_class=HTMLResponse)
async def create_campaign(
    request: Request,
    store: CampaignStore = Depends(get_campaign_store),
) -> Response:
    """Create one draft campaign; the slug comes from the name."""
    payload = await _payload(request)
    doc: dict[str, Any] = {
        "name": payload.get("name"),
        "kind": payload.get("kind"),
        "year": payload.get("year"),
        "slug": payload.get("slug"),
    }
    for key in CREATE_OPTIONAL:
        if key in payload:
            doc[key] = payload[key]
    try:
        row = store.create(doc)
    except CampaignError as exc:
        return _error_response(request, exc)
    if _wants_json(request):
        return JSONResponse({"campaign": _json_campaign(row)}, status_code=201)
    return RedirectResponse(
        url=f"/volunteers/campaigns/{row['slug']}?created=1", status_code=303
    )


@router.post("/campaigns/{slug}/rename", response_class=HTMLResponse)
async def rename_campaign(
    request: Request,
    slug: str,
    store: CampaignStore = Depends(get_campaign_store),
) -> Response:
    """Change the campaign's name only; the list and template are untouched."""
    payload = await _payload(request)
    try:
        row = store.rename(slug, payload.get("name") or "")
    except CampaignError as exc:
        if exc.code == "not_found":
            return _error_response(
                request, exc, back_url="/volunteers/campaigns", back_label="the campaigns"
            )
        return _error_response(
            request,
            exc,
            back_url=f"/volunteers/campaigns/{slug}/rename",
            back_label="the rename screen",
        )
    if _wants_json(request):
        return JSONResponse({"campaign": _json_campaign(row), "renamed": True})
    return RedirectResponse(
        url=f"/volunteers/campaigns/{slug}?renamed=1", status_code=303
    )


@router.post("/campaigns/{slug}/duplicate", response_class=HTMLResponse)
async def duplicate_campaign(
    request: Request,
    slug: str,
    store: CampaignStore = Depends(get_campaign_store),
) -> Response:
    """Copy the row onto the same list and template as a fresh draft."""
    try:
        new_slug = store.duplicate(slug)
    except CampaignError as exc:
        return _error_response(request, exc)
    if _wants_json(request):
        return JSONResponse(
            {"slug": new_slug, "source": slug, "duplicated": True}, status_code=201
        )
    return RedirectResponse(
        url=f"/volunteers/campaigns/{new_slug}?duplicated=1", status_code=303
    )


@router.post("/campaigns/{slug}/delete", response_class=HTMLResponse)
async def delete_campaign(
    request: Request,
    slug: str,
    confirm: str = "",
    store: CampaignStore = Depends(get_campaign_store),
) -> Response:
    """Delete the campaign and its ledger rows, but only with ``?confirm=1``."""
    payload = await _payload(request)
    confirmed_value = str(payload.get("confirm") or "").strip().lower()
    confirmed = confirm.strip().lower() in ("1", "true", "yes") or confirmed_value in (
        "1",
        "true",
        "yes",
        "on",
    )
    if not confirmed:
        try:
            references = store.references(slug)
        except CampaignError as exc:
            if exc.code == "not_found":
                raise HTTPException(status_code=404, detail="Campaign not found") from None
            return _error_response(request, exc)
        if _wants_json(request):
            return JSONResponse(
                {
                    "error": "Delete needs ?confirm=1.",
                    "code": "confirmation_required",
                    "would_delete": _json_campaign(references["campaign"]),
                    "sends": references["sends"],
                },
                status_code=409,
            )
        return templates.TemplateResponse(
            request,
            "campaigns/delete_confirm.html",
            {
                "slug": slug,
                "references": references,
                "campaign": references["campaign"],
                "not_confirmed": True,
                "active_nav": "volunteers.campaigns",
                "crumbs": _crumbs(
                    str(references["campaign"].get("name") or slug), "Delete"
                ),
            },
            status_code=409,
        )
    try:
        result = store.delete(slug, confirm=True)
    except CampaignError as exc:
        return _error_response(request, exc)
    if _wants_json(request):
        return JSONResponse({"deleted": True, **result})
    return RedirectResponse(url="/volunteers/campaigns?deleted=1", status_code=303)
