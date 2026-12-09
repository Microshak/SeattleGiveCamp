"""Campaign delivery, state and estimate endpoints (PRD 46).

Three routes, all on the campaign's own page:

``POST /campaigns/{slug}/delivery``
    validate and store the pace (interval, window, start date);
``POST /campaigns/{slug}/state``
    the only transition endpoint — ``submit_for_review``, ``approve``, ``start``,
    ``pause``, ``resume``, ``cancel`` — with the approval gate that refuses a
    campaign whose template is missing or has an error-level check;
``GET /campaigns/{slug}/estimate``
    the four-number JSON the Delivery tab and the assistant (PRD 54) read.

Nothing here sends mail and nothing here claims a recipient; the worker
(``python -m app.worker``) is the only sender and the CLI refuses to send in
this build.  Illegal transitions are a 409 listing the legal events; invalid
input is a 422 with the sentence to fix.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from app.campaign_stores import CampaignStore, get_campaign_store
from app.templating import templates
from sgc import pipeline
from sgc.enums import PIPELINE_EVENTS
from sgc.repo.campaigns import CampaignError

router = APIRouter()

CRUMBS = ["Volunteers", "Campaigns"]

#: Query values that make the Delivery tab re-render its estimate before save.
OVERRIDE_KEYS = ("interval_seconds", "window_start", "window_end", "start_at")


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


def _back(slug: str, tab: str = "3") -> str:
    return f"/volunteers/campaigns/{slug}?tab={tab}"


def _jsonable_delivery(delivery: dict[str, Any]) -> dict[str, Any]:
    start = delivery.get("start_at")
    return {
        "interval_seconds": delivery.get("interval_seconds"),
        "window_start": delivery.get("window_start"),
        "window_end": delivery.get("window_end"),
        "start_at": start.isoformat() if isinstance(start, datetime) else start,
    }


def _error_response(
    request: Request,
    message: str,
    *,
    code: str,
    status_code: int,
    slug: str,
    tab: str = "3",
    legal_events: Optional[list[str]] = None,
) -> Response:
    """The styled "not saved" page, or the same refusal as JSON."""
    if _wants_json(request):
        payload: dict[str, Any] = {"error": message, "code": code}
        if legal_events is not None:
            payload["legal_events"] = list(legal_events)
        return JSONResponse(payload, status_code=status_code)
    hint = ""
    if legal_events:
        listed = ", ".join(legal_events) if legal_events else "none"
        hint = f" Legal events from this state: {listed}."
    return templates.TemplateResponse(
        request,
        "errors/campaign.html",
        {
            "message": f"{message}{hint}",
            "back_url": _back(slug, tab),
            "back_label": "the campaign",
            "active_nav": "volunteers.campaigns",
            "crumbs": CRUMBS,
        },
        status_code=status_code,
    )


def _campaign_or_404(store: CampaignStore, slug: str) -> dict[str, Any]:
    try:
        return store.get(slug)
    except CampaignError as exc:
        if exc.code == "not_found":
            raise HTTPException(status_code=404, detail="Campaign not found") from None
        raise


# ---------------------------------------------------------------------------
# POST /campaigns/{slug}/delivery
# ---------------------------------------------------------------------------


@router.post("/campaigns/{slug}/delivery", response_class=HTMLResponse)
async def update_delivery(
    request: Request,
    slug: str,
    store: CampaignStore = Depends(get_campaign_store),
) -> Response:
    """Validate the three pace fields and write them on the campaign."""
    _campaign_or_404(store, slug)
    payload = await _payload(request)
    try:
        delivery = pipeline.validate_delivery(
            payload.get("interval_seconds"),
            payload.get("window_start"),
            payload.get("window_end"),
            payload.get("start_at"),
        )
        store.set_delivery(slug, delivery)
    except pipeline.DeliveryError as exc:
        return _error_response(
            request,
            str(exc),
            code=exc.code,
            status_code=exc.http_status,
            slug=slug,
        )
    except CampaignError as exc:
        return _error_response(
            request,
            str(exc),
            code=exc.code,
            status_code=exc.http_status,
            slug=slug,
        )
    if _wants_json(request):
        return JSONResponse({"delivery": _jsonable_delivery(delivery), "saved": True})
    return RedirectResponse(url=f"{_back(slug)}&delivery=saved", status_code=303)


# ---------------------------------------------------------------------------
# POST /campaigns/{slug}/state
# ---------------------------------------------------------------------------


@router.post("/campaigns/{slug}/state", response_class=HTMLResponse)
async def transition_state(
    request: Request,
    slug: str,
    store: CampaignStore = Depends(get_campaign_store),
) -> Response:
    """Fire one of the six public events, or refuse with the legal set."""
    campaign = _campaign_or_404(store, slug)
    state = pipeline.current_state(campaign)
    payload = await _payload(request)
    event = str(payload.get("event") or "").strip()
    legal = list(pipeline.legal_events(state))

    if event == "approve":
        approval = pipeline.approval_status(store.template_view(slug))
        if not approval["ok"]:
            return _error_response(
                request,
                f"Approval refused: {approval['reason']}",
                code="approval_blocked",
                status_code=409,
                slug=slug,
                legal_events=legal,
            )

    target = (
        pipeline.next_state(state, event) if event in PIPELINE_EVENTS else None
    )
    if target is None:
        label = pipeline.STATE_LABELS.get(state, state)
        return _error_response(
            request,
            (
                f"A campaign in {label} cannot accept {event or 'that action'!r}."
            ),
            code="illegal_transition",
            status_code=409,
            slug=slug,
            legal_events=legal,
        )

    try:
        updated = store.set_state(slug, target)
    except CampaignError as exc:
        return _error_response(
            request,
            str(exc),
            code=exc.code,
            status_code=exc.http_status,
            slug=slug,
        )
    if _wants_json(request):
        return JSONResponse(
            {
                "slug": slug,
                "event": event,
                "state": target,
                "campaign": {
                    "slug": str(updated.get("slug") or slug),
                    "name": str(updated.get("name") or ""),
                    "state": target,
                },
            }
        )
    tab = "4" if event == "start" else "3"
    return RedirectResponse(url=f"{_back(slug, tab)}&state={event}", status_code=303)


# ---------------------------------------------------------------------------
# GET /campaigns/{slug}/estimate
# ---------------------------------------------------------------------------


@router.get("/campaigns/{slug}/estimate")
def campaign_estimate(
    request: Request,
    slug: str,
    interval_seconds: str = "",
    window_start: str = "",
    window_end: str = "",
    store: CampaignStore = Depends(get_campaign_store),
) -> Response:
    """The count and both time-to-send figures, as four JSON numbers.

    Query overrides let the Delivery tab recalculate while a field is being
    edited; they are read only and never saved.
    """
    try:
        campaign = _campaign_or_404(store, slug)
    except HTTPException:
        return JSONResponse(
            {"error": "Campaign not found", "code": "not_found"}, status_code=404
        )
    audience = store.audience(slug)
    delivery = campaign.get("delivery") or {}
    interval = interval_seconds or delivery.get("interval_seconds") or pipeline.DEFAULT_INTERVAL
    start = window_start or delivery.get("window_start") or pipeline.DEFAULT_WINDOW[0]
    end = window_end or delivery.get("window_end") or pipeline.DEFAULT_WINDOW[1]
    try:
        interval_value = int(str(interval).strip())
        if interval_value < pipeline.MIN_INTERVAL:
            raise ValueError(
                f"interval must be at least {pipeline.MIN_INTERVAL} seconds"
            )
        values = pipeline.estimate(
            audience.get("will_send") or 0, interval_value, (start, end)
        )
    except (TypeError, ValueError) as exc:
        return JSONResponse(
            {"error": str(exc), "code": "invalid_estimate"}, status_code=422
        )
    return JSONResponse(values)
