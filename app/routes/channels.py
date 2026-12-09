"""Websites & listings — actionable channel tiles (PRD 47).

``GET /volunteers/listings`` renders the tile grid and the latest run log.
``POST /channels/{id}/run`` writes an audit row and starts one daemon thread,
returning the run id immediately (202).  The browser work happens in
``app.channel_runs``; this module never imports Playwright and never launches
Chrome.  ``POST /channels/{id}/mark-posted`` is the human confirmation and the
only path that writes ``status = posted``.

The JSON endpoint ``GET /channels/{id}/run/{run_id}`` is what the run log polls
every 1.5 s; the initial page renders the same steps server-side.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pymongo.errors import PyMongoError

from app import channel_runs
from app.channel_stores import (
    ChannelStore,
    group_tiles,
    get_channel_store,
    run_hint,
    run_view,
    season_label,
    summarize,
)
from app.templating import templates
from sgc.channels.copy import channel_copy
from sgc.facts import load_facts

router = APIRouter()

CRUMBS = ["Volunteers", "Websites & listings"]

LISTINGS_URL = "/volunteers/listings"


def _wants_html(request: Request) -> bool:
    """True for a browser form post, false for curl/the tile poller."""
    return "text/html" in request.headers.get("accept", "")


def _json_error(message: str, status_code: int) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status_code)


def _context(
    store: ChannelStore,
    *,
    run_id: str = "",
    posted: str = "",
    error: str = "",
    data_error: str = "",
) -> dict[str, Any]:
    """Everything the listings template renders, formed from one tile list."""
    tiles = store.tiles() if not data_error else []
    selected: Optional[Mapping[str, Any]] = None
    if data_error:
        selected = None
    elif run_id:
        selected = store.run(run_id)
    else:
        selected = store.latest_run()
    channel = None
    if selected:
        channel = store.get(str((selected.get("params") or {}).get("channel_id") or ""))
    found = next((tile for tile in tiles if tile["channel_id"] == posted), None)
    summary = summarize(tiles)
    return {
        "tiles": tiles,
        "groups": group_tiles(tiles),
        "summary": summary,
        "season": season_label(tiles),
        "percent": round(summary["posted"] * 100 / summary["total"]) if summary["total"] else 0,
        "selected_run": run_view(selected, channel) if selected else None,
        "run_hint": run_hint(selected, channel) if selected else "no run yet",
        "posted_name": str(found["name"]) if found else "",
        "posted": bool(posted),
        "error": error,
        "data_error": data_error,
        "active_nav": "volunteers.listings",
        "crumbs": CRUMBS,
    }


def _render(
    request: Request,
    store: ChannelStore,
    *,
    status_code: int = 200,
    **options: Any,
) -> HTMLResponse:
    """Render the page; a dead database is a note, never a traceback."""
    try:
        context = _context(store, **options)
    except PyMongoError as exc:
        context = _context(
            store,
            data_error=(
                "MongoDB is not answering, so the tile list is empty. "
                f"The runs are safe: {exc}"
            ),
        )
    return templates.TemplateResponse(
        request, "channels/listings.html", context, status_code=status_code
    )


@router.get("/volunteers/listings", response_class=HTMLResponse)
def listings(
    request: Request,
    run: str = "",
    posted: str = "",
    store: ChannelStore = Depends(get_channel_store),
) -> HTMLResponse:
    """The grid, its counts, and the latest (or ?run=<id>) run log."""
    return _render(request, store, run_id=run, posted=posted)


@router.post("/channels/{channel_id}/run", response_model=None)
def start_run(
    request: Request,
    channel_id: str,
    store: ChannelStore = Depends(get_channel_store),
) -> Response:
    """Start one run and return its id immediately; the thread does the work."""
    try:
        channel = store.get(channel_id)
        if channel is None:
            if _wants_html(request):
                return _render(
                    request,
                    store,
                    error=f"No listing channel has the id {channel_id!r}.",
                )
            return _json_error("Unknown listing channel", 404)
        if store.active_run(channel_id) is not None:
            if _wants_html(request):
                return _render(
                    request,
                    store,
                    error="That channel is already running. Wait for the current "
                    "run to stop before starting another.",
                )
            return _json_error("A run is already in progress for this channel", 409)
        run_id = channel_runs.start(store, channel)
    except PyMongoError as exc:
        if _wants_html(request):
            return _render(
                request,
                store,
                error=f"MongoDB is not answering, so the run was not started: {exc}",
            )
        return _json_error(f"MongoDB is not answering: {exc}", 503)
    if run_id is None:
        if _wants_html(request):
            return _render(
                request,
                store,
                error="That channel is already running.",
            )
        return _json_error("A run is already in progress for this channel", 409)
    if _wants_html(request):
        return _render(request, store, run_id=run_id, status_code=202)
    return JSONResponse(
        {
            "run_id": run_id,
            "channel_id": channel_id,
            "status": "queued",
            "url": f"/channels/{channel_id}/run/{run_id}",
        },
        status_code=202,
    )


@router.get("/channels/{channel_id}/run/{run_id}")
def run_status(
    channel_id: str,
    run_id: str,
    store: ChannelStore = Depends(get_channel_store),
) -> JSONResponse:
    """The JSON the run log polls: state, ordered steps, screenshot path."""
    run = store.run(run_id)
    params = (run or {}).get("params") or {}
    if run is None or str(params.get("channel_id") or "") != channel_id:
        return _json_error("Unknown run for this channel", 404)
    channel = store.get(channel_id)
    return JSONResponse(run_view(run, channel))


@router.get("/channels/{channel_id}/copy")
def listing_copy(
    channel_id: str, store: ChannelStore = Depends(get_channel_store)
) -> JSONResponse:
    """The listing copy for one channel, from its own text or from facts."""
    channel = store.get(channel_id)
    if channel is None:
        return _json_error("Unknown listing channel", 404)
    return JSONResponse(channel_copy(channel, load_facts()))


@router.post("/channels/{channel_id}/mark-posted")
def mark_posted(
    channel_id: str, store: ChannelStore = Depends(get_channel_store)
) -> Response:
    """The human's confirmation; the only writer of ``status = posted``."""
    result = store.mark_posted(channel_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Unknown listing channel")
    return RedirectResponse(
        url=f"{LISTINGS_URL}?posted={quote(channel_id)}", status_code=303
    )
