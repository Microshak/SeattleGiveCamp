"""The assistant's three verbs (PRD 54 §3B).

``POST /assistant/ask``
    a sentence in, an answer out.  When the sentence maps to record changes the
    answer carries a **plan** — a list of ops with their display copy — and a
    ``plan_id``.  Nothing is written yet.
``POST /assistant/apply``
    run that stored plan, in order, through the app's own routes (the executor
    uses ``httpx.ASGITransport`` against this same application), then keep the
    inverse plan for undo and write one ``runs`` row.
``POST /assistant/undo``
    run the inverse in reverse order; stop at the first failure and say which.

All three answer JSON.  There is no page here: the assistant is the floating
button every screen already carries (see ``partials/assistant.html``).  No op
sends, submits, posts or approves — :mod:`sgc.assistant.guards` refuses those
with 422 and "that is a human action", and the apply route re-checks a stored
plan against the same allowlist before it runs a single step.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response

from app.assistant_stores import (
    AuditLog,
    PlanStore,
    get_audit_log,
    get_plan_store,
    new_plan_id,
)
from app.campaign_stores import CampaignStore, get_campaign_store
from app.roster_stores import get_people_store
from sgc.assistant import guards, planner
from sgc.assistant.executor import Executor

router = APIRouter()

#: The one sentence a forbidden request gets, word for word (PRD 54 §7.7).
HUMAN_ACTION = guards.HUMAN_ACTION

#: What a person reads after "that is a human action".
HUMAN_ACTION_REPLY = (
    "Sending, submitting, posting and approving are human actions. I can plan "
    "and apply record changes; a person presses that button."
)

#: The longest message the assistant will plan from.  A pasted email with five
#: addresses is short; a book is not.
MAX_MESSAGE = 4000


async def _payload(request: Request) -> dict[str, Any]:
    """Read a JSON (or form) body into one plain dict."""
    content_type = request.headers.get("content-type", "")
    if content_type.startswith("application/json"):
        try:
            body = await request.json()
        except ValueError:
            return {}
        return dict(body) if isinstance(body, dict) else {}
    form = await request.form()
    return {key: str(value) for key, value in form.items()}


def _error(message: str, code: str, status_code: int, **extra: Any) -> JSONResponse:
    payload: dict[str, Any] = {"error": message, "code": code}
    payload.update(extra)
    return JSONResponse(payload, status_code=status_code)


def _refusal(exc: guards.GuardError) -> JSONResponse:
    """The JSON body for a refused op, with the sentence the UI shows."""
    payload = guards.describe_refusal(exc)
    if exc.code == "human_action":
        payload["reply"] = HUMAN_ACTION_REPLY
    else:
        payload["reply"] = f"{exc} I have not planned anything."
    return JSONResponse(payload, status_code=exc.status_code)


def _truthy(value: Any) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def _context_ids(raw: Any) -> list[str]:
    if isinstance(raw, (list, tuple)):
        return [str(item).strip() for item in raw if str(item).strip()]
    text = str(raw or "").strip()
    return [text] if text else []


# ---------------------------------------------------------------------------
# POST /assistant/ask
# ---------------------------------------------------------------------------


@router.post("/assistant/ask")
async def ask(
    request: Request,
    store: CampaignStore = Depends(get_campaign_store),
    people: Any = Depends(get_people_store),
    plans: PlanStore = Depends(get_plan_store),
) -> Response:
    """Plan (or answer) one sentence; writes nothing but the stored plan."""
    body = await _payload(request)
    message = str(body.get("message") or "").strip()
    if not message:
        return _error("Ask me something first.", "empty_message", 422)
    if len(message) > MAX_MESSAGE:
        return _error(
            f"That is longer than {MAX_MESSAGE} characters; trim it and ask again.",
            "message_too_long",
            413,
        )
    route = str(body.get("route") or "/").strip() or "/"
    try:
        planned = planner.plan(
            message,
            route=route,
            store=store,
            people=people,
            context_ids=_context_ids(body.get("context_ids")),
        )
    except guards.GuardError as exc:
        return _refusal(exc)
    except Exception:
        return _error(
            "I cannot read the campaign data right now, so I have not planned "
            "anything. Nothing was changed.",
            "data_unavailable",
            503,
        )
    steps = planned.get("plan") or []
    if not steps:
        return JSONResponse(
            {"reply": planned.get("reply", ""), "section": planned.get("section", "")}
        )
    plan = {
        "id": new_plan_id(),
        "route": route,
        "section": planned.get("section", ""),
        "steps": steps,
        "reply": planned.get("reply", ""),
        "note": planned.get("note", ""),
        "apply_label": planned.get("apply_label") or "Apply",
        "confirm": bool(planned.get("confirm")),
        "applied": False,
        "undone": False,
    }
    plans.save(plan)
    return JSONResponse(
        {
            "reply": plan["reply"],
            "plan": steps,
            "plan_id": plan["id"],
            "note": plan["note"],
            "apply_label": plan["apply_label"],
            "confirm": plan["confirm"],
            "section": plan["section"],
        }
    )


# ---------------------------------------------------------------------------
# POST /assistant/apply
# ---------------------------------------------------------------------------


@router.post("/assistant/apply")
async def apply_plan(
    request: Request,
    store: CampaignStore = Depends(get_campaign_store),
    plans: PlanStore = Depends(get_plan_store),
    audit: AuditLog = Depends(get_audit_log),
) -> Response:
    """Run a stored plan through the app's own routes, in order."""
    body = await _payload(request)
    plan_id = str(body.get("plan_id") or "").strip()
    plan = plans.get(plan_id)
    if plan is None:
        return _error("No plan has that id.", "not_found", 404)
    if plan.get("applied"):
        return _error(
            "That plan was already applied. Ask again for a new one.",
            "already_applied",
            409,
        )
    route = str(plan.get("route") or "")
    try:
        steps = guards.validate_plan(plan.get("steps") or [], route=route)
        guards.assert_confirmed(steps, _truthy(body.get("confirm")))
    except guards.GuardError as exc:
        return _refusal(exc)

    async with Executor(
        request.app,
        store=store,
        section=str(plan.get("section") or ""),
        route=route,
    ) as executor:
        outcome = await executor.apply(steps)

    failed = not outcome["ok"]
    audit.record(
        "assistant.apply",
        {
            "plan_id": plan["id"],
            "route": route,
            "ops": [str(step.get("op") or "") for step in steps],
        },
        counts={
            "ops": len(steps),
            "ok": sum(1 for result in outcome["results"] if result.get("ok")),
            "failed": sum(1 for result in outcome["results"] if not result.get("ok")),
        },
        error=outcome["message"] if failed else None,
    )
    plans.update(
        plan["id"],
        applied=True,
        results=outcome["results"],
        inverse=outcome.get("inverse") or [],
        card=outcome.get("card"),
        status=outcome["status"],
        message=outcome["message"],
    )
    return JSONResponse(
        {
            "plan_id": plan["id"],
            "ok": outcome["ok"],
            "status": outcome["status"],
            "results": outcome["results"],
            "message": outcome["message"],
            "card": outcome.get("card") or {},
            "campaign": outcome.get("campaign"),
            "undo": bool(outcome.get("inverse")),
            "note": outcome.get("note") or "",
        }
    )


# ---------------------------------------------------------------------------
# POST /assistant/undo
# ---------------------------------------------------------------------------


@router.post("/assistant/undo")
async def undo_plan(
    request: Request,
    store: CampaignStore = Depends(get_campaign_store),
    plans: PlanStore = Depends(get_plan_store),
    audit: AuditLog = Depends(get_audit_log),
) -> Response:
    """Run the plan's inverse as a unit; stop at the first failing step."""
    body = await _payload(request)
    plan_id = str(body.get("plan_id") or "").strip()
    plan = plans.get(plan_id)
    if plan is None:
        return _error("No plan has that id.", "not_found", 404)
    if not plan.get("applied"):
        return _error(
            "That plan has not been applied, so there is nothing to undo.",
            "not_applied",
            409,
        )
    if plan.get("undone"):
        return _error("That plan was already undone.", "already_undone", 409)
    inverse = plan.get("inverse") or []
    if not inverse:
        return _error(
            "That plan cannot be undone: the app cannot bring back a deleted "
            "campaign.",
            "no_inverse",
            409,
        )
    route = str(plan.get("route") or "")
    try:
        # Pressing Undo *is* the confirmation for the inverse's own delete; the
        # allowlist and the scope check still run on every step.
        steps = guards.validate_plan(inverse, route=route)
    except guards.GuardError as exc:
        return _refusal(exc)

    async with Executor(
        request.app,
        store=store,
        section=str(plan.get("section") or ""),
        route=route,
    ) as executor:
        outcome = await executor.undo(steps)

    audit.record(
        "assistant.undo",
        {
            "plan_id": plan["id"],
            "route": route,
            "ops": [str(step.get("op") or "") for step in steps],
        },
        counts={
            "ops": len(steps),
            "ok": sum(1 for result in outcome["results"] if result.get("ok")),
            "failed": sum(1 for result in outcome["results"] if not result.get("ok")),
        },
        error=outcome["message"] if not outcome["ok"] else None,
    )
    if outcome["ok"]:
        plans.update(plan["id"], undone=True, undo_message=outcome["message"])
    return JSONResponse(
        {
            "plan_id": plan["id"],
            "ok": outcome["ok"],
            "status": outcome["status"],
            "results": outcome["results"],
            "message": outcome["message"],
            "undone": bool(outcome["ok"]),
        }
    )


__all__ = ["HUMAN_ACTION", "HUMAN_ACTION_REPLY", "MAX_MESSAGE", "router"]
