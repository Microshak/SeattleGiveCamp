"""The assistant's allowlist and the one rule that has no exception.

Three jobs, in order of importance:

1. ``send``, ``submit``, ``post_channel`` and ``approve`` are forbidden.  Each
   of those is a human decision (BRIEF rule 3), so the guard refuses it with
   HTTP 422 and the sentence ``that is a human action``.  The planner checks
   this, the ask route checks it, and the apply route checks it again against the
   stored plan — a model answer cannot get an op past this module.
2. Every other op must be in :data:`ALLOWED_OPS`, must have the parameters its
   spec names, and must belong to the section the person is looking at.  The
   assistant is scoped by the screen, so a campaign op planned on the grants
   screen is refused before a request is issued.
3. Destructive operations must carry a confirmation.  A delete always produces a
   confirm plan; the apply route will not run an unconfirmed one.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping, Optional

from sgc.assistant import ops

#: The four operations that are never the assistant's to perform.  Word for
#: word: send, submit, post_channel, approve.  They are forbidden because each
#: one is a human action, and there is no config flag that changes that.
FORBIDDEN_OPS = frozenset({"send", "submit", "post_channel", "approve"})

#: What the refusal says.  The UI prints this sentence unchanged.
HUMAN_ACTION = "that is a human action"

#: Everything a plan may contain.  ``remove_people`` exists only as the inverse
#: of ``add_people``; the planner never proposes it.
ALLOWED_OPS = frozenset(ops.OP_SPECS)

HTTP_STATUS = 422


class GuardError(ValueError):
    """A plan or op refused by the allowlist.

    ``code`` is stable; ``op`` names the offending operation when there is one.
    """

    def __init__(
        self,
        message: str,
        *,
        code: str = "refused",
        op: str = "",
        status_code: int = HTTP_STATUS,
    ) -> None:
        self.code = code
        self.op = op
        self.status_code = status_code
        super().__init__(message)


def is_forbidden(name: Any) -> bool:
    """True for one of the four human actions."""
    return str(name or "").strip() in FORBIDDEN_OPS


def ensure_op_allowed(name: Any) -> str:
    """Return the clean op name, or refuse it.

    A forbidden name is refused with the exact sentence the PRD fixes.  An
    unknown name is refused too, but as an unknown operation rather than as a
    human action.
    """
    clean = str(name or "").strip()
    if clean in FORBIDDEN_OPS:
        raise GuardError(
            f"{clean}: {HUMAN_ACTION}.",
            code="human_action",
            op=clean,
        )
    if clean not in ALLOWED_OPS:
        raise GuardError(
            f"{clean or 'that'} is not something the assistant can do.",
            code="unknown_op",
            op=clean,
        )
    return clean


def validate_op(raw: Mapping[str, Any], *, route: Optional[str] = None) -> dict[str, Any]:
    """Validate one plan step against the allowlist, the schema and the scope."""
    if not isinstance(raw, Mapping):
        raise GuardError("A plan step must be an object.", code="invalid_op")
    name = ensure_op_allowed(raw.get("op"))
    try:
        item = ops.validate_op({**raw, "op": name})
    except ops.OpError as exc:
        raise GuardError(str(exc), code=exc.code, op=name) from None
    if route is not None:
        assert_in_scope(name, route)
    return item


def validate_plan(
    plan: Iterable[Mapping[str, Any]], *, route: Optional[str] = None
) -> list[dict[str, Any]]:
    """Validate every step, refusing the first bad one.  An empty plan is bad."""
    if not isinstance(plan, (list, tuple)):
        raise GuardError("A plan must be a list of steps.", code="invalid_plan")
    if not plan:
        raise GuardError("A plan needs at least one step.", code="invalid_plan")
    return [validate_op(item, route=route) for item in plan]


def section_for_route(route: str) -> str:
    """The section key the route belongs to (``""`` when unknown)."""
    return ops.section_for_route(route)


def assert_in_scope(op_name: str, route: str) -> str:
    """Refuse an op that belongs to a different screen's section."""
    found = ops.spec(op_name)
    section = section_for_route(route)
    if section != found.section:
        raise GuardError(
            (
                f"{op_name} belongs to {found.section.replace('.', ' ')}; this screen "
                "is outside that section, so I did not plan it."
            ),
            code="out_of_scope",
            op=op_name,
        )
    return section


def assert_path(section: str, path: str) -> str:
    """Refuse an HTTP path that is outside the section's endpoints (PRD 54 §7.9)."""
    if not ops.path_allowed(section, path):
        raise GuardError(
            f"{path} is outside {section}; the assistant is scoped to this screen.",
            code="out_of_scope",
        )
    return path


def is_destructive(op: Mapping[str, Any]) -> bool:
    """True when a step deletes something a person would miss."""
    try:
        return ops.spec(str(op.get("op") or "")).destructive
    except ops.OpError:
        return False


def requires_confirmation(plan: Iterable[Mapping[str, Any]]) -> bool:
    """The plan as a whole needs the confirm card (a delete always does)."""
    return any(is_destructive(op) for op in plan)


def assert_confirmed(plan: Iterable[Mapping[str, Any]], confirmed: bool) -> None:
    """Refuse a destructive plan that was not shown as a confirm plan."""
    if requires_confirmation(plan) and not confirmed:
        raise GuardError(
            "A delete needs the confirmation the plan card shows.",
            code="confirmation_required",
            status_code=409,
        )


def describe_refusal(exc: GuardError) -> dict[str, Any]:
    """The JSON body every assistant route returns for a refusal."""
    body: dict[str, Any] = {"error": str(exc), "code": exc.code}
    if exc.op:
        body["op"] = exc.op
    return body


__all__ = [
    "ALLOWED_OPS",
    "FORBIDDEN_OPS",
    "HTTP_STATUS",
    "HUMAN_ACTION",
    "GuardError",
    "assert_confirmed",
    "assert_in_scope",
    "assert_path",
    "describe_refusal",
    "ensure_op_allowed",
    "is_destructive",
    "is_forbidden",
    "requires_confirmation",
    "section_for_route",
    "validate_op",
    "validate_plan",
]
