"""Grants — tiles by month, and the form that fills itself (PRD 50).

``GET /money/grants`` is the calendar: one month group per ``YYYY-MM`` of
``due_date``, the current month marked, a four-card stat row and a segmented
filter.  ``GET /money/grants/profile`` edits the long answers once; the detail
page shows what the form asks, the answers a run will type and the history.

``POST /money/grants/{slug}/fill`` is the only thing here that touches Chrome:
it writes an audit row and starts one daemon thread (``app.grant_runs``) and
returns at once.  The driver fills and screenshots and stops; the run's last
line is "stopped before submit" and nothing on this screen submits a form.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pymongo.errors import PyMongoError

from app import grant_runs, grant_stores
from app.grant_stores import GrantsStore, get_grant_store
from app.templating import templates
from sgc.enums import GRANT_KINDS, GRANT_STATUS
from sgc.facts import FactsError, load_facts
from sgc.grants import fill as fill_lib
from sgc.repo.grants import GrantError

router = APIRouter()

CRUMBS = ["Money", "Grants"]

LIST_URL = "/money/grants"
PROFILE_URL = "/money/grants/profile"

#: The answers whose source is worth naming on the detail page.
ANSWER_SOURCES: dict[str, str] = {
    "legal_name": "facts.yaml",
    "ein": "facts.yaml",
    "status": "facts.yaml",
    "address": "facts.yaml",
    "founded": "facts.yaml",
    "contact_email": "facts.yaml",
    "website": "facts.yaml",
    "mission": "grant profile",
    "narrative": "grant profile",
    "budget": "grant profile",
    "outcomes": "grant profile",
    "organizations_reached": "ledger",
    "volunteers": "ledger",
    "campaigns_run": "ledger",
}


def _wants_html(request: Request) -> bool:
    """True for a browser form post, false for curl/the run poller."""
    return "text/html" in request.headers.get("accept", "")


def _json_error(message: str, status_code: int) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status_code)


def _local(url: str, fallback: str) -> str:
    """Only redirect inside the console; never to a posted absolute URL."""
    return url if url.startswith("/") and not url.startswith("//") else fallback


def _filter_name(value: str) -> str:
    return value if value in {key for key, _ in grant_stores.FILTERS} else "all"


def _answers(store: GrantsStore) -> tuple[list[dict[str, str]], str]:
    """The answer rows and a facts error message (empty when the file is fine)."""
    try:
        facts = load_facts()
        answers = fill_lib.answers_from(store.profile(), facts, store.ledger())
    except FactsError as exc:
        return [], str(exc)
    rows = [
        {
            "key": key,
            "label": fill_lib.ANSWER_LABELS.get(key, key),
            "value": value,
            "source": ANSWER_SOURCES.get(key, ""),
        }
        for key, value in answers.items()
    ]
    return rows, ""


# ---------------------------------------------------------------------------
# The calendar
# ---------------------------------------------------------------------------


def _list_context(
    store: GrantsStore,
    *,
    filter_name: str = "all",
    added: str = "",
    error: str = "",
    data_error: str = "",
    values: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    rows = store.rows() if not data_error else []
    now = grant_stores.today()
    current = _filter_name(filter_name)
    shown = grant_stores.filter_rows(rows, current, now)
    added_row = next((row for row in rows if row.get("slug") == added), None)
    return {
        "months": grant_stores.build_months(shown, now),
        "stats": grant_stores.summarize(rows, now),
        "filters": grant_stores.filter_options(rows, current, now),
        "ledger": store.ledger() if not data_error else {},
        "filter": current,
        "empty": not rows,
        "empty_filter": bool(rows) and not shown,
        "values": dict(values or {}),
        "kinds": GRANT_KINDS,
        "added": str(added_row.get("funder") or "") if added_row else "",
        "added_slug": added if added_row else "",
        "error": error,
        "data_error": data_error,
        "active_nav": "money.grants",
        "crumbs": CRUMBS,
    }


def _render_list(
    request: Request,
    store: GrantsStore,
    *,
    status_code: int = 200,
    **options: Any,
) -> HTMLResponse:
    try:
        context = _list_context(store, **options)
    except PyMongoError as exc:
        context = _list_context(
            store,
            data_error=(
                "MongoDB is not answering, so the grant calendar is empty. "
                f"Nothing was changed: {exc}"
            ),
        )
    return templates.TemplateResponse(
        request, "grants/list.html", context, status_code=status_code
    )


@router.get("/money/grants", response_class=HTMLResponse)
def grants_list(
    request: Request,
    filter: str = "all",
    added: str = "",
    store: GrantsStore = Depends(get_grant_store),
) -> HTMLResponse:
    """The tile board, one group per month, newest obligations included."""
    return _render_list(request, store, filter_name=filter, added=added)


@router.post("/money/grants", response_model=None)
async def grant_create(
    request: Request, store: GrantsStore = Depends(get_grant_store)
) -> Response:
    """Create one grant from the add form, then redirect to the calendar."""
    form = await request.form()
    payload = {
        "funder": form.get("funder", ""),
        "purpose": form.get("purpose", ""),
        "kind": form.get("kind", "application"),
        "amount": form.get("amount", ""),
        "due_date": form.get("due_date", ""),
        "url": form.get("url", ""),
        "required_fields": form.get("required_fields", ""),
        "required_docs": form.get("required_docs", ""),
        "notes": form.get("notes", ""),
    }
    try:
        row = store.create(payload)
    except GrantError as exc:
        return _render_list(
            request,
            store,
            error=str(exc),
            values=payload,
            status_code=400,
        )
    except PyMongoError as exc:
        return _render_list(
            request,
            store,
            error=f"MongoDB is not answering, so nothing was added: {exc}",
            values=payload,
            status_code=503,
        )
    return RedirectResponse(
        url=f"{LIST_URL}?added={quote(str(row.get('slug') or ''))}", status_code=303
    )


# ---------------------------------------------------------------------------
# The grant profile (registered before /money/grants/{slug})
# ---------------------------------------------------------------------------


def _profile_context(
    store: GrantsStore,
    *,
    saved: bool = False,
    error: str = "",
) -> dict[str, Any]:
    profile = store.profile()
    selected = {doc.get("path") for doc in profile.get("documents") or []}
    documents = [
        {**doc, "selected": doc.get("path") in selected}
        for doc in store.documents()
    ]
    answers, facts_error = _answers(store)
    return {
        "profile": profile,
        "documents": documents,
        "answers": answers,
        "facts_error": facts_error,
        "fields": grant_stores.PROFILE_TEXT_FIELDS,
        "saved": saved,
        "error": error,
        "active_nav": "money.grants",
        "crumbs": CRUMBS + ["Grant profile"],
    }


def _render_profile(
    request: Request,
    store: GrantsStore,
    *,
    status_code: int = 200,
    **options: Any,
) -> HTMLResponse:
    try:
        context = _profile_context(store, **options)
    except PyMongoError as exc:
        context = {
            "profile": dict(grant_stores.DEFAULT_PROFILE),
            "documents": [],
            "answers": [],
            "facts_error": "",
            "fields": grant_stores.PROFILE_TEXT_FIELDS,
            "saved": False,
            "error": f"MongoDB is not answering: {exc}",
            "active_nav": "money.grants",
            "crumbs": CRUMBS + ["Grant profile"],
        }
    return templates.TemplateResponse(
        request, "grants/profile.html", context, status_code=status_code
    )


@router.get("/money/grants/profile", response_class=HTMLResponse)
def grant_profile(
    request: Request,
    saved: str = "",
    store: GrantsStore = Depends(get_grant_store),
) -> HTMLResponse:
    """The long answers, written once and typed into every form."""
    return _render_profile(request, store, saved=bool(saved))


@router.post("/money/grants/profile", response_model=None)
async def grant_profile_save(
    request: Request, store: GrantsStore = Depends(get_grant_store)
) -> Response:
    """Store the profile and the documents the next fill may attach."""
    form = await request.form()
    known = {doc.get("path"): doc for doc in store.documents()}
    documents = [
        known[path] for path in form.getlist("document") if path in known
    ]
    payload: dict[str, Any] = {
        key: form.get(key, "") for key in grant_stores.PROFILE_TEXT_FIELDS
    }
    payload["documents"] = documents
    try:
        store.save_profile(payload)
    except PyMongoError as exc:
        return _render_profile(
            request,
            store,
            error=f"MongoDB is not answering, so the profile was not saved: {exc}",
            status_code=503,
        )
    return RedirectResponse(url=f"{PROFILE_URL}?saved=1", status_code=303)


# ---------------------------------------------------------------------------
# One grant
# ---------------------------------------------------------------------------


def _detail_context(
    store: GrantsStore,
    row: Mapping[str, Any],
    *,
    run_id: str = "",
    saved: str = "",
    error: str = "",
) -> dict[str, Any]:
    now = grant_stores.today()
    slug = str(row.get("slug") or "")
    answers, facts_error = _answers(store)
    history = store.history(slug)
    if run_id:
        selected = store.run(run_id)
        if selected is not None and str(
            (selected.get("params") or {}).get("slug") or ""
        ) != slug:
            selected = None
    else:
        selected = history[0] if history else None
    tile = grant_stores.tile_view(row, now)
    return {
        "grant": row,
        "tile": tile,
        "answers": answers,
        "answer_count": len(answers),
        "facts_error": facts_error,
        "missing_address": not facts_error and not any(
            item["key"] == "address" for item in answers
        ),
        "required_fields": list(row.get("required_fields") or []),
        "required_docs": list(row.get("required_docs") or []),
        "profile_documents": (store.profile().get("documents") or []),
        "history": grant_stores.history_items(history),
        "selected_run": grant_stores.run_view(selected) if selected else None,
        "run_hint": grant_stores.run_hint(selected),
        "statuses": GRANT_STATUS,
        "saved": saved,
        "error": error,
        "active_nav": "money.grants",
        "crumbs": CRUMBS + [str(row.get("funder") or slug)],
    }


def _render_detail(
    request: Request,
    store: GrantsStore,
    row: Mapping[str, Any],
    *,
    status_code: int = 200,
    **options: Any,
) -> HTMLResponse:
    try:
        context = _detail_context(store, row, **options)
    except PyMongoError as exc:
        context = {
            "grant": row,
            "tile": grant_stores.tile_view(row, grant_stores.today()),
            "answers": [],
            "answer_count": 0,
            "facts_error": "",
            "missing_address": False,
            "required_fields": [],
            "required_docs": [],
            "profile_documents": [],
            "history": [],
            "selected_run": None,
            "run_hint": "run history unavailable",
            "statuses": GRANT_STATUS,
            "saved": "",
            "error": f"MongoDB is not answering: {exc}",
            "active_nav": "money.grants",
            "crumbs": CRUMBS + [str(row.get("funder") or "")],
        }
    return templates.TemplateResponse(
        request, "grants/detail.html", context, status_code=status_code
    )


@router.get("/money/grants/{slug}", response_class=HTMLResponse)
def grant_detail(
    request: Request,
    slug: str,
    run: str = "",
    saved: str = "",
    store: GrantsStore = Depends(get_grant_store),
) -> HTMLResponse:
    """What the form asks, what will be typed, the documents and the history."""
    row = store.get(slug)
    if row is None:
        raise HTTPException(status_code=404, detail="Unknown grant")
    return _render_detail(request, store, row, run_id=run, saved=saved)


@router.post("/money/grants/{slug}/field", response_model=None)
async def grant_edit_field(
    request: Request,
    slug: str,
    store: GrantsStore = Depends(get_grant_store),
) -> Response:
    """Inline edit of one field; a due-date change moves the tile's month."""
    row = store.get(slug)
    if row is None:
        raise HTTPException(status_code=404, detail="Unknown grant")
    form = await request.form()
    field = str(form.get("field") or "")
    value = str(form.get("value") or "")
    fallback = f"{LIST_URL}/{quote(slug)}"
    next_url = _local(str(form.get("next") or ""), fallback)
    try:
        store.update_field(slug, field, value)
    except GrantError as exc:
        return _render_detail(request, store, row, error=str(exc), status_code=400)
    except PyMongoError as exc:
        return _render_detail(
            request,
            store,
            row,
            error=f"MongoDB is not answering, so nothing was saved: {exc}",
            status_code=503,
        )
    return RedirectResponse(url=next_url, status_code=303)


@router.post("/money/grants/{slug}/status", response_model=None)
async def grant_set_status(
    request: Request,
    slug: str,
    store: GrantsStore = Depends(get_grant_store),
) -> Response:
    """Move one grant through the status machine; invalid moves are refused."""
    row = store.get(slug)
    if row is None:
        raise HTTPException(status_code=404, detail="Unknown grant")
    form = await request.form()
    status = str(form.get("status") or "")
    try:
        store.set_status(slug, status)
    except GrantError as exc:
        return _render_detail(request, store, row, error=str(exc), status_code=400)
    except PyMongoError as exc:
        return _render_detail(
            request,
            store,
            row,
            error=f"MongoDB is not answering, so the status was not changed: {exc}",
            status_code=503,
        )
    return RedirectResponse(
        url=f"{LIST_URL}/{quote(slug)}?saved={quote(status)}", status_code=303
    )


# ---------------------------------------------------------------------------
# Fill: one background run, streamed like a listing run
# ---------------------------------------------------------------------------


@router.post("/money/grants/{slug}/fill", response_model=None)
def grant_fill(
    request: Request,
    slug: str,
    store: GrantsStore = Depends(get_grant_store),
) -> Response:
    """Start the CDP fill; the driver stops before submit."""
    row = store.get(slug)
    if row is None:
        if _wants_html(request):
            raise HTTPException(status_code=404, detail="Unknown grant")
        return _json_error("Unknown grant", 404)

    if str(row.get("kind")) == "report":
        message = "This row is a reporting obligation, not a form to fill."
        if _wants_html(request):
            return _render_detail(request, store, row, error=message, status_code=400)
        return _json_error(message, 400)
    if not str(row.get("url") or "").strip():
        message = "no form URL recorded — add the funder's form URL first."
        if _wants_html(request):
            return _render_detail(request, store, row, error=message, status_code=400)
        return _json_error(message, 400)

    try:
        if store.active_run(slug) is not None:
            message = "This grant is already filling. Wait for that run to stop."
            if _wants_html(request):
                return _render_detail(request, store, row, error=message)
            return _json_error(message, 409)
        run_id = grant_runs.start(store, row)
    except GrantError as exc:
        if _wants_html(request):
            return _render_detail(request, store, row, error=str(exc), status_code=400)
        return _json_error(str(exc), 400)
    except PyMongoError as exc:
        message = f"MongoDB is not answering, so the run was not started: {exc}"
        if _wants_html(request):
            return _render_detail(request, store, row, error=message, status_code=503)
        return _json_error(message, 503)

    if run_id is None:
        message = "This grant is already filling."
        if _wants_html(request):
            return _render_detail(request, store, row, error=message)
        return _json_error(message, 409)
    if _wants_html(request):
        return RedirectResponse(
            url=f"{LIST_URL}/{quote(slug)}?run={quote(str(run_id))}", status_code=303
        )
    return JSONResponse(
        {
            "run_id": str(run_id),
            "slug": slug,
            "status": "queued",
            "url": f"{LIST_URL}/{quote(slug)}/fill/{run_id}",
        },
        status_code=202,
    )


@router.get("/money/grants/{slug}/fill/{run_id}")
def grant_fill_status(
    slug: str, run_id: str, store: GrantsStore = Depends(get_grant_store)
) -> JSONResponse:
    """The JSON the run log polls: state, ordered steps, screenshot path."""
    run = store.run(run_id)
    params = (run or {}).get("params") or {}
    if run is None or str(params.get("slug") or "") != slug:
        return _json_error("Unknown run for this grant", 404)
    return JSONResponse(grant_stores.run_view(run))
