"""What a plan step is: the operation schema and its allowlist.

A plan is a list of plain dicts, each naming exactly one operation and the
values that operation needs::

    [{"op": "create_campaign", "name": ..., ...},
     {"op": "copy_list_from", "campaign": ..., "source": ..., "members": [...]},
     {"op": "copy_template_from", "campaign": ..., "template": ...},
     {"op": "set_delivery", "campaign": ..., "interval_seconds": ...}]

The display fields (``summary``, ``detail``, ``ic``, ``touches``, ``leaves``)
are part of the dict so the same structure is the plan card and the payload.
:func:`validate_op` is the only door in: an unknown op, an unknown parameter or
a missing required value is refused before anything runs.  The forbidden
operations live in :mod:`sgc.assistant.guards`, not here, because "never send"
is a rule about the assistant, not about the data model.

Two boundaries are data, not prose:

``section``
    the screen an op belongs to.  The assistant is scoped by the screen the
    person is looking at, so :func:`sgc.assistant.guards.assert_in_scope`
    refuses a campaign op planned on the grants screen.
``endpoint``
    the console route the executor calls for the op.  The executor asks
    :func:`path_allowed` before every request, so an op cannot reach a corner
    of the app its section does not own.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Optional

#: The one section the assistant writes today.  A second section would add its
#: own specs; the route check in ``guards`` uses this value.
SECTION_CAMPAIGNS = "volunteers.campaigns"

#: Route prefix -> section key, longest first.  The assistant is scoped by the
#: screen the person is looking at, so this mapping is the scope boundary.
SECTION_ROUTES: tuple[tuple[str, str], ...] = (
    ("/volunteers/campaigns", SECTION_CAMPAIGNS),
    ("/volunteers/report", "volunteers.report"),
    ("/volunteers/listings", "volunteers.listings"),
    ("/volunteers/communities", "volunteers.communities"),
    ("/volunteers", "volunteers.roster"),
    ("/nonprofits/notes", "nonprofits.notes"),
    ("/nonprofits", "nonprofits.roster"),
    ("/money/sponsors", "money.sponsors"),
    ("/money/grants", "money.grants"),
    ("/settings/facts", "settings.facts"),
    ("/settings/integrations", "settings.integrations"),
    ("/settings/data", "settings.data"),
)

#: Endpoint prefixes each section may touch.  The executor calls
#: :func:`path_allowed` before every request, so an op cannot reach a corner of
#: the app its section does not own even if its handler were wrong.
SECTION_PATHS: dict[str, tuple[str, ...]] = {
    SECTION_CAMPAIGNS: ("/campaigns", "/templates"),
}


def section_for_route(route: str) -> str:
    """The section key for a screen path, or ``""`` for an unknown screen."""
    clean = str(route or "").split("?", 1)[0].split("#", 1)[0].strip()
    if not clean.startswith("/"):
        return ""
    for prefix, key in SECTION_ROUTES:
        if clean == prefix or clean.startswith(prefix + "/"):
            return key
    return ""


def path_allowed(section: str, path: str) -> bool:
    """True when *path* belongs to the section's own endpoints."""
    clean = str(path or "").split("?", 1)[0]
    return any(
        clean == prefix or clean.startswith(prefix + "/")
        for prefix in SECTION_PATHS.get(section, ())
    )


@dataclass(frozen=True)
class OpSpec:
    """One operation: what it is called, what it may name, where it lands."""

    name: str
    section: str
    params: tuple[str, ...]
    required: tuple[str, ...]
    endpoint: str
    label: str
    icon: str
    destructive: bool = False
    confirm: bool = False
    inverse: Optional[str] = None

    def allows(self, key: str) -> bool:
        return key in self.params


#: Every operation the assistant may propose or execute.  ``remove_people`` is
#: an internal inverse for ``add_people`` (and for the list a copy adds); the
#: planner never proposes it on its own.
OP_SPECS: dict[str, OpSpec] = {
    "create_campaign": OpSpec(
        name="create_campaign",
        section=SECTION_CAMPAIGNS,
        params=("name", "slug", "kind", "year", "list_id", "list_name", "audience"),
        required=("name", "kind"),
        endpoint="POST /campaigns",
        label="Create draft campaign",
        icon="+",
        inverse="delete_campaign",
    ),
    "copy_list_from": OpSpec(
        name="copy_list_from",
        section=SECTION_CAMPAIGNS,
        params=("campaign", "source", "members", "list_id", "list_name"),
        required=("campaign", "source"),
        endpoint="POST /campaigns/{campaign}/audience/add",
        label="Copy list",
        icon="⧉",
    ),
    "copy_template_from": OpSpec(
        name="copy_template_from",
        section=SECTION_CAMPAIGNS,
        params=("campaign", "template", "name"),
        required=("campaign", "template"),
        endpoint="POST /templates/{template}/duplicate",
        label="Copy template",
        icon="⧉",
    ),
    "set_delivery": OpSpec(
        name="set_delivery",
        section=SECTION_CAMPAIGNS,
        params=(
            "campaign",
            "interval_seconds",
            "window_start",
            "window_end",
            "start_at",
            "previous",
        ),
        required=("campaign", "interval_seconds", "window_start", "window_end"),
        endpoint="POST /campaigns/{campaign}/delivery",
        label="Save pace",
        icon="⏱",
        inverse="set_delivery",
    ),
    "rename_campaign": OpSpec(
        name="rename_campaign",
        section=SECTION_CAMPAIGNS,
        params=("campaign", "name", "previous_name"),
        required=("campaign", "name"),
        endpoint="POST /campaigns/{campaign}/rename",
        label="Rename campaign",
        icon="✎",
        inverse="rename_campaign",
    ),
    "duplicate_campaign": OpSpec(
        name="duplicate_campaign",
        section=SECTION_CAMPAIGNS,
        params=("source", "name"),
        required=("source",),
        endpoint="POST /campaigns/{source}/duplicate",
        label="Duplicate campaign",
        icon="⧉",
        inverse="delete_campaign",
    ),
    "delete_campaign": OpSpec(
        name="delete_campaign",
        section=SECTION_CAMPAIGNS,
        params=("campaign", "sends", "list_name", "list_people", "template_name"),
        required=("campaign",),
        endpoint="POST /campaigns/{campaign}/delete",
        label="Delete campaign",
        icon="−",
        destructive=True,
        confirm=True,
    ),
    "add_people": OpSpec(
        name="add_people",
        section=SECTION_CAMPAIGNS,
        params=("campaign", "people"),
        required=("campaign", "people"),
        endpoint="POST /campaigns/{campaign}/audience/add",
        label="Add people",
        icon="+",
        inverse="remove_people",
    ),
    "remove_people": OpSpec(
        name="remove_people",
        section=SECTION_CAMPAIGNS,
        params=("campaign", "people"),
        required=("campaign", "people"),
        endpoint="POST /campaigns/{campaign}/audience/remove",
        label="Remove people",
        icon="−",
    ),
}

#: Keys a plan item may carry in addition to the op's parameters.  They are
#: display copy, never sent to a route.
DISPLAY_KEYS = frozenset({"op", "summary", "detail", "ic", "touches", "leaves"})


class OpError(ValueError):
    """A plan item is not a valid operation.

    ``code`` is stable so a route or a test can branch on it; the message is the
    sentence a person would read.
    """

    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        super().__init__(message or code)


def spec(name: str) -> OpSpec:
    """The spec for an op name, or ``OpError('unknown_op')``."""
    clean = str(name or "").strip()
    found = OP_SPECS.get(clean)
    if found is None:
        raise OpError("unknown_op", f"{clean or 'that'} is not an operation I have.")
    return found


def validate_op(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Return one normalised plan item, or raise :class:`OpError`.

    The check is deliberately strict: a model answer with an extra key is a
    rejected answer, not a silently ignored one.
    """
    if not isinstance(raw, Mapping):
        raise OpError("invalid_op", "A plan step must be an object.")
    name = str(raw.get("op") or "").strip()
    found = spec(name)
    unknown = set(raw) - DISPLAY_KEYS - set(found.params)
    if unknown:
        raise OpError(
            "unknown_param",
            f"{name} does not take {', '.join(sorted(unknown))}.",
        )
    item: dict[str, Any] = {"op": name}
    for key, value in raw.items():
        if key == "op":
            continue
        if isinstance(value, str):
            value = value.strip()
        item[key] = value
    for key in found.required:
        if item.get(key) in (None, "", []):
            raise OpError("missing_param", f"{name} needs {key}.")
    if not str(item.get("summary") or "").strip():
        item["summary"] = found.label
    if not str(item.get("detail") or "").strip():
        item["detail"] = ""
    if not str(item.get("ic") or "").strip():
        item["ic"] = found.icon
    return item


def validate_plan(plan: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Validate every step of a plan; an empty plan is not a plan."""
    if not isinstance(plan, (list, tuple)):
        raise OpError("invalid_plan", "A plan must be a list of steps.")
    steps = [validate_op(item) for item in plan]
    if not steps:
        raise OpError("invalid_plan", "A plan needs at least one step.")
    return steps


def make(
    op: str,
    *,
    summary: str,
    detail: str,
    touches: str = "",
    leaves: str = "",
    icon: str = "",
    **params: Any,
) -> dict[str, Any]:
    """Build one plan item with its display copy, validated.

    ``op`` is positional because several operations have a ``name`` parameter
    of their own (``create_campaign``, ``rename_campaign``).
    """
    return validate_op(
        {
            "op": op,
            **params,
            "summary": summary,
            "detail": detail,
            "touches": touches,
            "leaves": leaves,
            "ic": icon,
        }
    )


__all__ = [
    "DISPLAY_KEYS",
    "OP_SPECS",
    "OpError",
    "OpSpec",
    "SECTION_CAMPAIGNS",
    "SECTION_PATHS",
    "SECTION_ROUTES",
    "make",
    "path_allowed",
    "section_for_route",
    "spec",
    "validate_op",
    "validate_plan",
]
