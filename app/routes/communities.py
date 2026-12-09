"""Communities — Reddit, Meetup, Discord and the rest (PRD 48).

``GET /volunteers/communities`` renders the tile grid with a platform filter.
``GET /volunteers/communities/{id}`` renders one room: its rules, its copy, its
history and the outcome form.

The three writes are all POSTs and all audited:

``POST /volunteers/communities/{id}/run``   a browser draft; the thread starts it
``POST /channels/{id}/copy``                regenerate the copy from facts + rules
``POST /channels/{id}/mark``                the human's posted/rejected/skipped

The run path lives under the screen because ``POST /channels/{id}/run`` already
means a listing-site run (PRD 47).  Nothing here launches Chrome itself: the
browser work is ``app.channel_runs`` with the store below, and the driver stops
before the site's control.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pymongo.errors import PyMongoError

from app import channel_runs
from app.community_stores import (
    CommunityStore,
    build_tile,
    filter_tiles,
    get_community_store,
    platform_counts,
    recorded_outcome,
    run_hint,
    run_view,
    season_label,
    segments,
    summarize,
)
from app.templating import templates
from sgc.communities import (
    FILTERS,
    action_for,
    filter_label,
    manual_steps,
    mark_error,
    why_manual,
)
from sgc.copywriter import channel_copy
from sgc.facts import FactsError

router = APIRouter()

CRUMBS = ["Volunteers", "Communities"]
GRID_URL = "/volunteers/communities"

FILTER_KEYS = {name for name, _label, _platforms in FILTERS}


def _wants_html(request: Request) -> bool:
    """True for a browser form post, false for curl/the tile poller."""
    return "text/html" in request.headers.get("accept", "")


def _json_error(message: str, status_code: int) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status_code)


def _filter_key(platform: str) -> str:
    return platform if platform in FILTER_KEYS else "all"


def _grid_context(
    store: CommunityStore,
    platform: str,
    *,
    run_id: str = "",
    marked: str = "",
    copied: str = "",
    error: str = "",
    data_error: str = "",
) -> dict[str, Any]:
    """Everything the grid renders, formed once from one tile list."""
    all_tiles: list[dict[str, Any]] = []
    selected_run: Optional[Mapping[str, Any]] = None
    channel: Optional[Mapping[str, Any]] = None
    if not data_error:
        all_tiles = store.tiles("all")
        selected_run = store.run(run_id) if run_id else store.latest_run()
        if selected_run:
            selected_channel = str(
                (selected_run.get("params") or {}).get("channel_id") or ""
            )
            channel = store.get(selected_channel)
    tiles = filter_tiles(all_tiles, platform)
    summary = summarize(tiles)
    counts = platform_counts(all_tiles)
    manual_tile = next((tile for tile in tiles if tile["state"] == "manual"), None)
    manual_channel = store.get(manual_tile["channel_id"]) if manual_tile else None
    manual_copy = channel_copy(manual_channel) if manual_channel else None
    return {
        "channel": None,
        "tile": None,
        "copy": None,
        "room_notes": [],
        "rules": [],
        "steps": [],
        "manual_why": "",
        "history": [],
        "tiles": tiles,
        "segments": segments(counts, platform),
        "platform": platform,
        "platform_label": filter_label(platform),
        "summary": summary,
        "season": season_label(all_tiles),
        "percent": round(summary["posted"] * 100 / summary["total"])
        if summary["total"]
        else 0,
        "selected_run": run_view(selected_run, channel) if selected_run else None,
        "run_hint": run_hint(selected_run, channel) if selected_run else "no run yet",
        "manual_tile": manual_tile,
        "manual_channel": manual_channel,
        "manual_copy": manual_copy,
        "manual_steps": manual_steps(manual_channel) if manual_channel else [],
        "marked": marked,
        "copied": bool(copied),
        "error": error,
        "data_error": data_error,
        "active_nav": "volunteers.communities",
        "crumbs": CRUMBS,
    }


def _detail_context(
    store: CommunityStore,
    channel: Mapping[str, Any],
    *,
    marked: str = "",
    copied: str = "",
    error: str = "",
) -> dict[str, Any]:
    """One room's rules, copy, manual steps and audit history."""
    run = store.run(str(channel.get("last_run_id") or ""))
    tile = build_tile(channel, run)
    copy = channel_copy(channel)
    steps = manual_steps(channel) if action_for(channel) == "manual_steps" else []
    history = store.history(str(channel.get("channel_id") or ""))
    if not history:
        recorded = recorded_outcome(channel)
        if recorded:
            history = [recorded]
    return {
        "channel": channel,
        "tile": tile,
        "copy": copy,
        "room_notes": [
            str(note.get("text") or "")
            for note in channel.get("notes") or []
            if isinstance(note, Mapping) and note.get("text")
        ],
        "rules": copy["rules"],
        "steps": steps,
        "manual_why": why_manual(channel) if steps else "",
        "history": history,
        "tiles": [],
        "segments": [],
        "platform": "all",
        "platform_label": "All",
        "summary": summarize([]),
        "season": season_label([channel]),
        "percent": 0,
        "selected_run": None,
        "run_hint": "no run yet",
        "manual_tile": None,
        "manual_channel": None,
        "manual_copy": None,
        "manual_steps": [],
        "marked": marked,
        "copied": bool(copied),
        "error": error,
        "data_error": "",
        "active_nav": "volunteers.communities",
        "crumbs": CRUMBS + [str(channel.get("name") or channel.get("channel_id") or "")],
    }


def _render(
    request: Request,
    store: CommunityStore,
    *,
    status_code: int = 200,
    **options: Any,
) -> HTMLResponse:
    """Render the grid, or a dead database as a note instead of a traceback."""
    platform = options.pop("platform", "all")
    try:
        context = _grid_context(store, platform, **options)
    except PyMongoError as exc:
        context = _grid_context(
            store,
            platform,
            data_error=(
                "MongoDB is not answering, so the tile list is empty. "
                f"The runs are safe: {exc}"
            ),
        )
    return templates.TemplateResponse(
        request, "channels/communities.html", context, status_code=status_code
    )


def _render_detail(
    request: Request,
    store: CommunityStore,
    channel: Mapping[str, Any],
    *,
    status_code: int = 200,
    **options: Any,
) -> HTMLResponse:
    try:
        context = _detail_context(store, channel, **options)
    except PyMongoError as exc:
        return _render(
            request,
            store,
            platform="all",
            data_error=f"MongoDB is not answering, so this room cannot be read: {exc}",
        )
    return templates.TemplateResponse(
        request, "channels/communities.html", context, status_code=status_code
    )


@router.get("/volunteers/communities", response_class=HTMLResponse)
def communities(
    request: Request,
    platform: str = "all",
    run: str = "",
    marked: str = "",
    copied: str = "",
    store: CommunityStore = Depends(get_community_store),
) -> HTMLResponse:
    """The grid, its platform filter and the latest (or ?run=<id>) run log."""
    return _render(
        request,
        store,
        platform=_filter_key(platform),
        run_id=run,
        marked=marked,
        copied=copied,
    )


@router.get("/volunteers/communities/{channel_id}", response_class=HTMLResponse)
def community_detail(
    request: Request,
    channel_id: str,
    marked: str = "",
    copied: str = "",
    store: CommunityStore = Depends(get_community_store),
) -> Response:
    """One room: rules, copy, history and the outcome form."""
    try:
        channel = store.get(channel_id)
    except PyMongoError as exc:
        return _render(
            request,
            store,
            platform="all",
            error=f"MongoDB is not answering, so this room cannot be read: {exc}",
        )
    if channel is None:
        raise HTTPException(status_code=404, detail="Community not found")
    return _render_detail(request, store, channel, marked=marked, copied=copied)


@router.post("/volunteers/communities/{channel_id}/run", response_model=None)
def start_run(
    request: Request,
    channel_id: str,
    store: CommunityStore = Depends(get_community_store),
) -> Response:
    """Start one browser draft and return its id immediately; nothing posts."""
    try:
        channel = store.get(channel_id)
        if channel is None:
            if _wants_html(request):
                return _render(
                    request,
                    store,
                    platform="all",
                    error=f"No community channel has the id {channel_id!r}.",
                )
            return _json_error("Unknown community channel", 404)
        action = action_for(channel)
        if action == "manual_steps":
            message = (
                f"{channel.get('name') or channel_id} is done by hand — its tile "
                "has the steps and the copy. No browser was opened."
            )
            if _wants_html(request):
                return _render(
                    request, store, platform="all", error=message, status_code=409
                )
            return _json_error(message, 409)
        if store.active_run(channel_id) is not None:
            if _wants_html(request):
                return _render(
                    request,
                    store,
                    platform="all",
                    error="That room is already running. Wait for the current run "
                    "to stop before starting another.",
                )
            return _json_error("A run is already in progress for this room", 409)
        run_id = channel_runs.start(store, channel)
    except PyMongoError as exc:
        if _wants_html(request):
            return _render(
                request,
                store,
                platform="all",
                error=f"MongoDB is not answering, so the run was not started: {exc}",
            )
        return _json_error(f"MongoDB is not answering: {exc}", 503)
    if run_id is None:
        return _json_error("A run is already in progress for this room", 409)
    if _wants_html(request):
        return _render(
            request,
            store,
            platform="all",
            run_id=run_id,
            status_code=202,
        )
    return JSONResponse(
        {
            "run_id": run_id,
            "channel_id": channel_id,
            "action": action,
            "status": "queued",
            "url": f"/volunteers/communities/{channel_id}/run/{run_id}",
        },
        status_code=202,
    )


@router.get("/volunteers/communities/{channel_id}/run/{run_id}")
def run_status(
    channel_id: str,
    run_id: str,
    store: CommunityStore = Depends(get_community_store),
) -> JSONResponse:
    """The JSON the run log polls: state, ordered steps, screenshot path."""
    try:
        run = store.run(run_id)
        params = (run or {}).get("params") or {}
        if run is None or str(params.get("channel_id") or "") != channel_id:
            return _json_error("Unknown run for this room", 404)
        channel = store.get(channel_id)
    except PyMongoError as exc:
        return _json_error(f"MongoDB is not answering: {exc}", 503)
    return JSONResponse(run_view(run, channel))


@router.post("/channels/{channel_id}/copy", response_model=None)
def regenerate_copy(
    request: Request,
    channel_id: str,
    store: CommunityStore = Depends(get_community_store),
) -> Response:
    """Regenerate this room's copy from facts.yaml and its rules."""
    try:
        channel = store.get(channel_id)
    except PyMongoError as exc:
        return _json_error(f"MongoDB is not answering: {exc}", 503)
    if channel is None:
        return _json_error("Unknown community channel", 404)
    try:
        copy = store.regenerate_copy(channel_id)
    except FactsError as exc:
        message = f"facts.yaml could not be read, so nothing was regenerated: {exc}"
        if _wants_html(request):
            return _render_detail(request, store, channel, error=message, status_code=500)
        return _json_error(message, 500)
    except PyMongoError as exc:
        message = f"MongoDB is not answering, so nothing was regenerated: {exc}"
        if _wants_html(request):
            return _render(
                request, store, platform="all", error=message, status_code=503
            )
        return _json_error(message, 503)
    if copy is None:
        return _json_error("Unknown community channel", 404)
    if _wants_html(request):
        return RedirectResponse(
            url=f"{GRID_URL}/{quote(channel_id)}?copied=1", status_code=303
        )
    return JSONResponse(copy)


@router.post("/channels/{channel_id}/mark", response_model=None)
async def mark(
    request: Request,
    channel_id: str,
    store: CommunityStore = Depends(get_community_store),
) -> Response:
    """Record the human's outcome; a rejection needs its reason."""
    try:
        channel = store.get(channel_id)
    except PyMongoError as exc:
        return _json_error(f"MongoDB is not answering: {exc}", 503)
    if channel is None:
        return _json_error("Unknown community channel", 404)
    form = await request.form()
    status = str(form.get("status") or "").strip()
    reason = str(form.get("reason") or "").strip()
    url = str(form.get("url") or "").strip()
    error = mark_error(status, reason, url)
    if error:
        if _wants_html(request):
            return _render_detail(
                request, store, channel, error=error, status_code=422
            )
        return _json_error(error, 422)
    try:
        result = store.mark(channel_id, status, reason=reason, url=url)
    except ValueError as exc:
        if _wants_html(request):
            return _render_detail(
                request, store, channel, error=str(exc), status_code=422
            )
        return _json_error(str(exc), 422)
    except PyMongoError as exc:
        return _json_error(f"MongoDB is not answering: {exc}", 503)
    if result is None:
        return _json_error("Unknown community channel", 404)
    if _wants_html(request):
        return RedirectResponse(
            url=f"{GRID_URL}/{quote(channel_id)}?marked={quote(status)}", status_code=303
        )
    return JSONResponse(
        {"channel_id": channel_id, "status": status, "run_id": result["run_id"]}
    )
