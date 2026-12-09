"""Sponsors — the board, one agreement and the benefits still owed (PRD 51).

``GET /money/sponsors`` is the screen: every ``sponsor_prospect`` organization
grouped by stage, the owed-benefit banner, the four stat cards and a right pane
for the selected sponsor.  ``POST /money/sponsors/{org_id}/stage`` makes one
legal pipeline move.  ``POST``/``DELETE /agreements/{id}/benefit/{key}`` ticks a
benefit with its evidence, or undoes it.

Nothing here sends mail, moves money or contacts a sponsor.  ``payment_status``
is recorded, not reconciled.  An agreement is created through
``sgc.repo.sponsors.create_agreement`` (seed/tests/future PRD); this screen
displays and fulfils it, and a sponsor without one shows why the checklist is
disabled instead of hiding the gap.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from pymongo.errors import PyMongoError

from app.sponsor_stores import (
    SponsorStore,
    build_board,
    csv_text,
    default_sponsor,
    get_sponsor_store,
    remember_owed,
    selected_sponsor,
    summarize,
)
from app.templating import templates
from sgc.facts import load_facts
from sgc.repo.sponsors import (
    BENEFIT_LABELS,
    SponsorError,
    owed_summary,
    stage_label,
)

router = APIRouter()

CRUMBS = ["Money", "Sponsors"]

BOARD_URL = "/money/sponsors"

#: Form values that mean "undo this benefit" instead of "mark it delivered".
TRUTHY = frozenset({"1", "true", "on", "yes"})


def _wants_json(request: Request) -> bool:
    """True for an API caller, false for a browser form post."""
    if request.query_params.get("format") == "json":
        return True
    if request.method == "DELETE":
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


def _json_error(
    message: str, status_code: int, **extra: Any
) -> JSONResponse:
    return JSONResponse(
        {"error": message, "code": extra.pop("code", "")}, status_code=status_code
    )


def _board(
    store: SponsorStore,
    *,
    org: str = "",
    error: str = "",
    data_error: str = "",
    moved: str = "",
    delivered: str = "",
    undone: str = "",
) -> dict[str, Any]:
    """Build the board, the selection and the roll-up in one place."""
    facts = load_facts()
    tiers = list(facts.tiers)
    sponsors: list[dict[str, Any]] = []
    agreements: list[dict[str, Any]] = []
    if not data_error:
        try:
            sponsors = store.sponsors()
            agreements = store.agreements()
        except PyMongoError as exc:
            sponsors = []
            agreements = []
            data_error = (
                "MongoDB is not answering, so the board is empty. "
                f"Nothing was changed: {exc}"
            )
    by_org = {
        str(agreement.get("org_id")): agreement
        for agreement in agreements
        if agreement.get("org_id") is not None
    }
    owed = owed_summary(sponsors, agreements)
    if not data_error:
        # A failed read must not overwrite the last honest badge with a zero.
        remember_owed(int(owed["benefits"]))

    if org and not data_error:
        choice = next(
            (row for row in sponsors if str(row.get("_id")) == org), None
        )
        if choice is None:
            raise HTTPException(status_code=404, detail="Unknown sponsor")
    else:
        choice = default_sponsor(sponsors, by_org)
    agreement = by_org.get(str(choice.get("_id"))) if choice is not None else None
    selected = selected_sponsor(choice, agreement, tiers)
    board = build_board(
        sponsors,
        by_org,
        tiers,
        selected_id=str(choice.get("_id")) if choice is not None else "",
    )
    return {
        "board": board,
        "stats": summarize(sponsors, agreements, tiers, owed),
        "owed": owed,
        "selected": selected,
        "sponsor_count": len(sponsors),
        "agreement_count": len(agreements),
        "tiers": [{"name": tier.name, "amount": tier.amount} for tier in tiers],
        "delivered": delivered,
        "delivered_label": BENEFIT_LABELS.get(delivered, delivered),
        "undone": undone,
        "undone_label": BENEFIT_LABELS.get(undone, undone),
        "moved": moved,
        "moved_label": stage_label(moved) if moved else "",
        "error": error,
        "data_error": data_error,
        "active_nav": "money.sponsors",
        "crumbs": CRUMBS,
    }


def _render(
    request: Request,
    store: SponsorStore,
    *,
    status_code: int = 200,
    **options: Any,
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "sponsors/board.html",
        _board(store, **options),
        status_code=status_code,
    )


@router.get("/money/sponsors", response_class=HTMLResponse)
def sponsors_board(
    request: Request,
    org: str = "",
    moved: str = "",
    delivered: str = "",
    undone: str = "",
    store: SponsorStore = Depends(get_sponsor_store),
) -> HTMLResponse:
    """The pipeline board and the selected sponsor's agreement."""
    return _render(
        request,
        store,
        org=org,
        moved=moved,
        delivered=delivered,
        undone=undone,
    )


# ---------------------------------------------------------------------------
# The stage machine
# ---------------------------------------------------------------------------


@router.post("/money/sponsors/{org_id}/stage", response_model=None)
async def sponsor_set_stage(
    request: Request,
    org_id: str,
    store: SponsorStore = Depends(get_sponsor_store),
) -> Response:
    """Move one sponsor one legal step; an illegal move is a 409 + legal set."""
    payload = await _payload(request)
    stage = str(payload.get("stage") or "").strip()
    try:
        result = store.set_stage(org_id, stage)
    except SponsorError as exc:
        if _wants_json(request):
            return JSONResponse(
                {
                    "error": str(exc),
                    "code": exc.code,
                    "legal_next": list(exc.legal_next),
                },
                status_code=exc.http_status,
            )
        try:
            return _render(
                request,
                store,
                org=org_id,
                error=str(exc),
                status_code=exc.http_status,
            )
        except PyMongoError as db_exc:
            raise HTTPException(status_code=503, detail=str(db_exc)) from None
    except PyMongoError as exc:
        message = f"MongoDB is not answering, so the stage was not changed: {exc}"
        if _wants_json(request):
            return _json_error(message, 503, code="database_unavailable")
        return _render(request, store, org=org_id, error=message, status_code=503)

    if _wants_json(request):
        return JSONResponse(
            {
                "org_id": result["org_id"],
                "from_stage": result["from_stage"],
                "stage": result["stage"],
                "legal_next": result["legal_next"],
                "run_id": result.get("run_id"),
            }
        )
    return RedirectResponse(
        url=f"{BOARD_URL}?org={quote(str(result['org_id']))}"
        f"&moved={quote(str(result['stage']))}",
        status_code=303,
    )


# ---------------------------------------------------------------------------
# The benefit checklist
# ---------------------------------------------------------------------------


async def _benefit_action(
    request: Request,
    store: SponsorStore,
    agreement_id: str,
    key: str,
    *,
    force_json: bool,
) -> Response:
    payload = await _payload(request)
    undo = force_json or str(payload.get("undo") or "").lower() in TRUTHY
    evidence = str(payload.get("evidence") or "")
    try:
        agreement = store.agreement(agreement_id)
        if agreement is None:
            raise SponsorError(
                "not_found", "No agreement is recorded for that sponsor yet."
            )
        result = (
            store.undo_benefit(agreement_id, key)
            if undo
            else store.mark_benefit(agreement_id, key, evidence)
        )
    except SponsorError as exc:
        if force_json or _wants_json(request):
            return JSONResponse(
                {"error": str(exc), "code": exc.code},
                status_code=exc.http_status,
            )
        org_id = ""
        try:
            found = store.agreement(agreement_id)
            if found is not None:
                org_id = str(found.get("org_id") or "")
        except PyMongoError:
            org_id = ""
        return _render(
            request,
            store,
            org=org_id,
            error=str(exc),
            status_code=exc.http_status,
        )
    except PyMongoError as exc:
        message = f"MongoDB is not answering, so the benefit was not saved: {exc}"
        if force_json or _wants_json(request):
            return _json_error(message, 503, code="database_unavailable")
        return _render(request, store, error=message, status_code=503)

    org_id = str(result.get("org_id") or "")
    benefit = next(
        (
            item
            for item in result.get("benefits") or []
            if str(item.get("key") or "") == key
        ),
        {},
    )
    if force_json or _wants_json(request):
        delivered_at = benefit.get("delivered_at")
        return JSONResponse(
            {
                "agreement_id": agreement_id,
                "org_id": org_id,
                "key": key,
                "action": "undone" if undo else "delivered",
                "delivered_at": delivered_at.isoformat() if delivered_at else None,
                "evidence": str(benefit.get("evidence") or ""),
            }
        )
    flag = f"undone={quote(key)}" if undo else f"delivered={quote(key)}"
    return RedirectResponse(
        url=f"{BOARD_URL}?org={quote(org_id)}&{flag}", status_code=303
    )


@router.post("/agreements/{agreement_id}/benefit/{key}", response_model=None)
async def benefit_mark(
    request: Request,
    agreement_id: str,
    key: str,
    store: SponsorStore = Depends(get_sponsor_store),
) -> Response:
    """Tick a benefit with its evidence, or ``undo=1`` to clear it again."""
    return await _benefit_action(
        request, store, agreement_id, key, force_json=False
    )


@router.delete("/agreements/{agreement_id}/benefit/{key}", response_model=None)
async def benefit_undo(
    request: Request,
    agreement_id: str,
    key: str,
    store: SponsorStore = Depends(get_sponsor_store),
) -> Response:
    """The PRD's DELETE: clear the timestamp and evidence for one benefit."""
    return await _benefit_action(
        request, store, agreement_id, key, force_json=True
    )


# ---------------------------------------------------------------------------
# The shirt printer's CSV
# ---------------------------------------------------------------------------


@router.get("/money/sponsors.csv")
def sponsors_csv(
    store: SponsorStore = Depends(get_sponsor_store),
) -> Response:
    """One page, no pagination: signed sponsors, tier, facts amount, logo y/n."""
    tiers = list(load_facts().tiers)
    try:
        sponsors = store.sponsors()
        agreements = store.agreements()
    except PyMongoError as exc:
        return PlainTextResponse(
            f"MongoDB is not answering, so the sponsor CSV was not built: {exc}",
            status_code=503,
        )
    return Response(
        content=csv_text(sponsors, agreements, tiers),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="sponsors.csv"'},
    )
