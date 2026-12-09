"""Turn one sentence into a plan, or an honest answer (PRD 54 §6.3).

The assistant is a second caller of the console, not a second data path: this
module only *reads* (the campaign list, a campaign's list, the roster) so it can
show what a plan would touch.  Every write happens later, through the executor,
against the app's own routes.

Two modes:

**rule mode** is the default and needs no model.  It matches the documented
intents — a new campaign from a copy, rename, duplicate, delete, add people,
change the interval — deterministically, so the same sentence always produces
the same plan.

**model mode** is opt-in and exists only when ``SGC_LLM_URL`` is set in the
environment (never in a file).  The model's answer is parsed and then validated
by :mod:`sgc.assistant.guards` against the same op schema and allowlist; an
answer that fails validation is refused, never executed.  A transport or parsing
failure falls back to rule mode, so the console still works with a broken model.

Nothing here sends, submits, posts or approves.  The four forbidden operations
are refused before a plan is even looked at, and again by the guards.
"""

from __future__ import annotations

import json
import os
import re
from datetime import date, datetime
from typing import Any, Iterable, Mapping, Optional

import httpx

from sgc import pipeline
from sgc.assistant import guards, ops
from sgc.facts import FactsError, load_facts
from sgc.normalize import slugify

#: What the assistant calls each screen in its own replies.
SECTION_LABELS: dict[str, str] = {
    ops.SECTION_CAMPAIGNS: "Volunteers → Campaigns",
    "volunteers.roster": "Volunteers → Roster",
    "volunteers.report": "Volunteers → Report",
    "volunteers.listings": "Volunteers → Websites & listings",
    "volunteers.communities": "Volunteers → Communities",
    "nonprofits.roster": "Nonprofits → Roster",
    "nonprofits.notes": "Nonprofits → Notes",
    "money.sponsors": "Money → Sponsors",
    "money.grants": "Money → Grants",
    "settings.facts": "Settings → Facts",
    "settings.integrations": "Settings → Integrations",
    "settings.data": "Settings → Data & backups",
}

#: What the assistant can actually do, per section.  Only the campaigns screen
#: has operations in this build; the empty list is the honest answer elsewhere
#: and the sentence the template answers with names the screen that does.
CAPABILITIES: dict[str, tuple[str, ...]] = {
    ops.SECTION_CAMPAIGNS: (
        "create a draft campaign from a copy",
        "rename a campaign",
        "duplicate a campaign",
        "delete a campaign (it always shows the counts and waits)",
        "add people to a campaign's list",
        "change the send interval",
        "answer who has not been asked yet",
    ),
}

#: The refusal the whole package shares (PRD 54 §7.7).
HUMAN_ACTION = guards.HUMAN_ACTION

#: Environment keys for the optional model.  Read at call time, never stored.
LLM_URL_ENV = "SGC_LLM_URL"
LLM_KEY_ENV = "SGC_LLM_KEY"
LLM_MODEL_ENV = "SGC_LLM_MODEL"
LLM_TIMEOUT = 20.0

#: Words that make a request a human action, whatever the screen.
_FORBIDDEN_WORDS = re.compile(
    r"\b(send|sends|sending|submit|submits|submitting|approve|approves|"
    r"approving|post|posts|posting|post_channel)\b",
    re.IGNORECASE,
)
_NEGATIONS = re.compile(
    r"\b(not|never|cannot|can't|don't|doesn't|won't|without|no)\b", re.IGNORECASE
)
_CAPABILITY_QUESTION = re.compile(
    r"\b(what can (you|i) (do|say)|what do you do|help|capabilities)\b", re.IGNORECASE
)
_DELETE = re.compile(r"\b(delete|remove|get rid of)\b", re.IGNORECASE)
_RENAME = re.compile(r"\bres?name\b", re.IGNORECASE)
_DUPLICATE = re.compile(r"\b(duplicate|clone)\b", re.IGNORECASE)
_NEW = re.compile(
    r"\b(new|another|create|make|build|start)\b", re.IGNORECASE
)
_INTERVAL = re.compile(
    r"\b(\d+)\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?)\b", re.IGNORECASE
)
_INTERVAL_HINT = re.compile(
    r"\b(interval|apart|spacing|pace|every)\b", re.IGNORECASE
)
_ASKED = re.compile(
    r"\b(who|how many)\b.*\b(not been asked|never (been )?asked|not contacted|"
    r"not emailed|have not been)\b",
    re.IGNORECASE,
)
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_YEAR = re.compile(r"\b(19|20)\d{2}\b")
_TOKEN = re.compile(r"[a-z0-9']+")

#: Words that name the *shape* of a request rather than a campaign.  They are
#: not scored when matching "the student groups campaign" to a row.
_STOPWORDS = frozenset(
    {
        "the", "a", "an", "and", "but", "or", "for", "from", "of", "to", "in",
        "on", "with", "at", "by", "this", "that", "these", "those", "it", "its",
        "my", "our", "me", "us", "i", "you", "please", "can", "could", "would",
        "new", "another", "create", "make", "build", "start", "campaign",
        "campaigns", "copy", "template", "templates", "list", "lists", "people",
        "person", "add", "rename", "rename", "named", "name", "called", "next",
        "year", "again", "same", "one", "all", "them", "they", "should", "do",
        "does", "is", "are", "was", "were", "be", "been", "has", "have", "had",
    }
)


# ---------------------------------------------------------------------------
# Small shared shapes
# ---------------------------------------------------------------------------


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _reply(text: str, *, section: str = "") -> dict[str, Any]:
    """An answer with no plan (the PRD's ``{reply}`` shape)."""
    return {"reply": text, "section": section}


def _plan_result(
    reply: str,
    steps: list[dict[str, Any]],
    *,
    note: str = "",
    section: str = "",
    apply_label: str = "",
) -> dict[str, Any]:
    """An answer with a plan, the plan card's note and its button label."""
    return {
        "reply": reply,
        "plan": steps,
        "note": note,
        "apply_label": apply_label or _apply_label(steps),
        "confirm": guards.requires_confirmation(steps),
        "section": section,
    }


def _apply_label(steps: Iterable[Mapping[str, Any]]) -> str:
    names = {str(step.get("op") or "") for step in steps}
    if "delete_campaign" in names and len(names) == 1:
        return "Delete campaign"
    if "create_campaign" in names:
        return "Create draft campaign"
    return "Apply"


def capabilities(section: str) -> tuple[str, ...]:
    """The documented actions of one section (empty when it has none yet)."""
    return CAPABILITIES.get(section, ())


def section_label(section: str) -> str:
    return SECTION_LABELS.get(section, "this screen")


def capabilities_reply(section: str, *, refusal: bool = False) -> str:
    """The honest "here is what I can do" sentence, with the section's list."""
    label = section_label(section)
    items = capabilities(section)
    if not items:
        text = (
            f"Nothing on this screen yet — {label} has no assistant actions in "
            "this build. The campaign actions are under Volunteers → Campaigns."
        )
        if refusal:
            return f"I can't do that yet — here is what I can do here: {text}"
        return text
    listed = ", ".join(items[:-1]) + f", and {items[-1]}" if len(items) > 1 else items[0]
    if refusal:
        return f"I can't do that yet — here is what I can do here: {listed}."
    return f"On {label} I can {listed}."


# ---------------------------------------------------------------------------
# The human-action rule, before any planning
# ---------------------------------------------------------------------------


def _refuse_human_actions(message: str) -> None:
    """Refuse a request to send/submit/post/approve, with HTTP 422 (§7.7)."""
    match = _FORBIDDEN_WORDS.search(message)
    if match is None or _NEGATIONS.search(message):
        return
    word = match.group(1).lower()
    if word in ("post", "posts", "posting"):
        word = "post_channel"
    elif word in ("sends", "sending"):
        word = "send"
    elif word in ("submits", "submitting"):
        word = "submit"
    elif word in ("approves", "approving"):
        word = "approve"
    raise guards.GuardError(
        f"{word}: {HUMAN_ACTION}.",
        code="human_action",
        op=word,
    )


# ---------------------------------------------------------------------------
# Reading the campaign data (read-only; the executor is the only writer)
# ---------------------------------------------------------------------------


def _rows(store: Any) -> list[dict[str, Any]]:
    if store is None:
        return []
    rows = store.list() or []
    return [
        dict(row)
        for row in rows
        if isinstance(row, Mapping) and str(row.get("slug") or "").strip()
    ]


def _tokens(text: str) -> list[str]:
    return [
        token
        for token in _TOKEN.findall(text.lower())
        if token not in _STOPWORDS and len(token) > 1
    ]


def _name_tokens(row: Mapping[str, Any]) -> set[str]:
    name = str(row.get("name") or "")
    slug = str(row.get("slug") or "").replace("-", " ")
    return set(_TOKEN.findall(f"{name} {slug}".lower()))


def _score(message: str, row: Mapping[str, Any]) -> int:
    tokens = _tokens(message)
    if not tokens:
        return 0
    year = str(row.get("year") or "")
    names = _name_tokens(row)
    score = 0
    for token in tokens:
        if token.isdigit() and len(token) == 4:
            if token == year:
                score += 2
            continue
        if token in names:
            score += 1
    return score


def _match(message: str, rows: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """The one campaign the sentence names, or ``None`` when it is ambiguous."""
    scored = [(_score(message, row), row) for row in rows]
    best = max((score for score, _ in scored), default=0)
    if best <= 0:
        return None
    winners = [row for score, row in scored if score == best]
    if len(winners) == 1:
        return winners[0]
    # A year alone matches every campaign of that year; only a name token
    # breaks the tie.  Two equal name matches stay ambiguous.
    named = [
        row
        for row in winners
        if set(_tokens(message)) & _name_tokens(row)
    ]
    return named[0] if len(named) == 1 else None


def _route_slug(route: str) -> str:
    prefix = "/volunteers/campaigns/"
    clean = str(route or "").split("?", 1)[0].rstrip("/")
    if not clean.startswith(prefix):
        return ""
    rest = clean[len(prefix):]
    if not rest or "/" in rest or rest in ("rename", "delete"):
        return ""
    return rest


def _context_row(
    route: str, context_ids: Iterable[str], rows: list[dict[str, Any]]
) -> Optional[dict[str, Any]]:
    wanted = [str(value).strip() for value in context_ids or () if str(value).strip()]
    wanted.append(_route_slug(route))
    by_slug = {str(row.get("slug")): row for row in rows}
    for slug in wanted:
        if slug in by_slug:
            return by_slug[slug]
    return None


def _target(
    message: str,
    route: str,
    context_ids: Iterable[str],
    rows: list[dict[str, Any]],
) -> Optional[dict[str, Any]]:
    """The campaign a sentence is about: what it names, else the screen's."""
    return _match(message, rows) or _context_row(route, context_ids, rows)


def _card(store: Any, slug: str) -> dict[str, Any]:
    if store is None or not slug:
        return {}
    try:
        return dict(store.get(slug) or {})
    except Exception:
        return {}


def _members(store: Any, slug: str) -> list[dict[str, str]]:
    """The member references on a campaign's materialised list."""
    card = _card(store, slug)
    found = [
        member
        for member in card.get("members") or []
        if isinstance(member, Mapping) and member.get("id") not in (None, "")
    ]
    if not found and store is not None:
        # The read model resolves the same references; it is the same list.
        try:
            view = store.audience(slug) or {}
        except Exception:
            view = {}
        found = [
            row
            for row in view.get("rows") or []
            if isinstance(row, Mapping) and row.get("id") not in (None, "")
        ]
    return [
        {"kind": str(member.get("kind") or "person"), "id": str(member["id"])}
        for member in found
    ]


def _sends(references: Mapping[str, Any]) -> int:
    """The send-record count, whether the reader returns a dict or a total."""
    value = references.get("sends") or 0
    if isinstance(value, Mapping):
        return sum(int(count or 0) for count in value.values())
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _event_year() -> Optional[int]:
    """The event year from ``facts.yaml``; ``None`` when it is not known yet."""
    try:
        year = load_facts().event.year
    except (FactsError, OSError, ValueError):
        return None
    return int(year) if year else None


def _next_name(source: str, year: Optional[int]) -> str:
    """The source name with the event year substituted; a copy otherwise."""
    clean = _clean(source)
    if year:
        replaced = _YEAR.sub(str(year), clean, count=1)
        if replaced != clean:
            return replaced
        return f"{clean} {year}"
    return f"{clean} copy"


def _start_value(delivery: Mapping[str, Any]) -> str:
    """The stored start date as ``YYYY-MM-DD`` (a value the route accepts)."""
    value = (delivery or {}).get("start_at")
    if isinstance(value, datetime):
        return value.astimezone().date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str) and value.strip():
        return value.strip()[:10]
    return ""


def _start_is_past(delivery: Mapping[str, Any]) -> bool:
    value = (delivery or {}).get("start_at")
    if isinstance(value, datetime):
        return value.astimezone().date() < datetime.now().astimezone().date()
    if isinstance(value, date):
        return value < date.today()
    return False


# ---------------------------------------------------------------------------
# The documented intents
# ---------------------------------------------------------------------------


def _names(rows: Iterable[Mapping[str, Any]]) -> str:
    labels = [str(row.get("name") or row.get("slug") or "") for row in rows]
    labels = [label for label in labels if label]
    if not labels:
        return ""
    if len(labels) == 1:
        return labels[0]
    return ", ".join(labels[:-1]) + f", or {labels[-1]}"


def _new_campaign(
    message: str,
    route: str,
    context_ids: Iterable[str],
    rows: list[dict[str, Any]],
    store: Any,
) -> dict[str, Any]:
    """The PRD's four-step plan: create, copy list, copy template, set pace."""
    source = _match(message, rows) or _context_row(route, context_ids, rows)
    if source is None or not str(source.get("slug") or "").strip():
        return _reply(
            (
                "Which campaign should I copy? Name it — for example "
                "\u201cnew campaign, copy the 2026 volunteers list and template\u201d. "
                f"I can see {_names(rows) or 'no campaigns yet'}."
            ),
            section=ops.SECTION_CAMPAIGNS,
        )
    source_slug = str(source["slug"])
    source_name = str(source.get("name") or source_slug)
    card = _card(store, source_slug)
    year = _event_year() or (
        int(card["year"]) if str(card.get("year") or "").isdigit() else None
    )
    name = _next_name(source_name, year)
    slug = slugify(name) or ""
    kind = str(
        (getattr(store, "kind", "") if store is not None else "")
        or "volunteer_recruitment"
    )
    members = _members(store, source_slug)
    people = len(members)
    template = (card.get("template") or {}) if isinstance(card, Mapping) else {}
    template_id = str(template.get("id") or "")
    template_name = str(template.get("name") or template_id)
    delivery = dict(card.get("delivery") or {})
    interval = int(delivery.get("interval_seconds") or pipeline.DEFAULT_INTERVAL)
    window_start = str(delivery.get("window_start") or pipeline.DEFAULT_WINDOW[0])
    window_end = str(delivery.get("window_end") or pipeline.DEFAULT_WINDOW[1])

    steps = [
        ops.make(
            "create_campaign",
            summary=f"Create campaign \u201c{name}\u201d",
            detail="New record. Draft state, so nothing can send yet.",
            touches="a new empty campaign row",
            leaves="every existing campaign",
            icon="+",
            name=name,
            slug=slug,
            kind=kind,
            year=year,
        ),
        ops.make(
            "copy_list_from",
            summary=f"Copy list \u201c{str((card.get('list') or {}).get('name') or source_name)}\u201d",
            detail=(
                f"{people} people copied \u2014 the original stays untouched"
                if people
                else "The source list is empty, so the new campaign starts empty too"
            ),
            touches=f"{people} member references on the new campaign",
            leaves=f"the \u201c{source_name}\u201d list and every roster row",
            icon="⧉",
            campaign=slug,
            source=source_slug,
            members=members,
        ),
    ]
    if template_id:
        steps.append(
            ops.make(
                "copy_template_from",
                summary=f"Copy template \u201c{template_name}\u201d",
                detail="Subject and HTML copied; edits apply to the copy only",
                touches="one new template file, bound to the new campaign",
                leaves=f"the \u201c{template_name}\u201d file and every other campaign",
                icon="⧉",
                campaign=slug,
                template=template_id,
                name=template_name,
            )
        )
    steps.append(
        ops.make(
            "set_delivery",
            summary=(
                f"Interval {interval} s, window {window_start}\u2013{window_end}"
            ),
            detail=(
                f"Same pace as the \u201c{source_name}\u201d campaign \u2014 "
                "nothing is queued"
                if delivery.get("interval_seconds")
                else "The console's default pace \u2014 nothing is queued"
            ),
            touches="the new campaign's delivery pace",
            leaves="every send, approval and state field",
            icon="\u23f1",
            campaign=slug,
            interval_seconds=interval,
            window_start=window_start,
            window_end=window_end,
        )
    )
    note = (
        f"Copies, not links. Editing the \u201c{name}\u201d campaign will never "
        f"change \u201c{source_name}\u201d."
    )
    tail = "" if template_id else " It has no template bound, so I left that step out."
    return _plan_result(
        (
            "Two things to confirm before I touch anything \u2014 the name, and "
            f"the pace.{tail}"
        ),
        steps,
        note=note,
        section=ops.SECTION_CAMPAIGNS,
        apply_label="Create draft campaign",
    )


def _delete(
    message: str,
    route: str,
    context_ids: Iterable[str],
    rows: list[dict[str, Any]],
    store: Any,
) -> dict[str, Any]:
    """A confirm plan: the counts and what survives, before anything is removed."""
    target = _target(message, route, context_ids, rows)
    if target is None:
        return _reply(
            f"Which campaign should I delete? {_names(rows) or 'There are none yet.'}",
            section=ops.SECTION_CAMPAIGNS,
        )
    slug = str(target["slug"])
    name = str(target.get("name") or slug)
    references: Mapping[str, Any] = {}
    if store is not None:
        try:
            references = store.references(slug) or {}
        except Exception:
            references = {}
    sends = _sends(references)
    bound_list = references.get("list") or {}
    bound_template = references.get("template") or {}
    list_name = str(bound_list.get("name") or "")
    list_people = int(bound_list.get("people") or 0)
    template_name = str(bound_template.get("name") or "")
    survives: list[str] = []
    if list_name:
        survives.append(f"the list \u201c{list_name}\u201d ({list_people} people)")
    if template_name:
        survives.append(f"the template \u201c{template_name}\u201d")
    detail = (
        f"1 campaign, {sends} send record{'s' if sends != 1 else ''}. "
        + (
            "Keeps " + " and ".join(survives) + "."
            if survives
            else "Keeps no list or template \u2014 none are bound; the roster rows stay."
        )
    )
    step = ops.make(
        "delete_campaign",
        summary=f"Delete \u201c{name}\u201d",
        detail=detail,
        touches=f"the campaign and its {sends} send record{'s' if sends != 1 else ''}",
        leaves=", ".join(survives) or "the roster rows",
        icon="\u2212",
        campaign=slug,
        sends=sends,
        list_name=list_name,
        list_people=list_people,
        template_name=template_name,
    )
    note = (
        "This cannot be undone. A campaign is a binding, not a container: the "
        "list, the template and the roster rows stay exactly where they are."
    )
    return _plan_result(
        (
            "Deleting a campaign never deletes the list or the template. Check "
            "the plan; nothing is gone until you confirm."
        ),
        [step],
        note=note,
        section=ops.SECTION_CAMPAIGNS,
        apply_label="Delete campaign",
    )


def _duplicate(
    message: str,
    route: str,
    context_ids: Iterable[str],
    rows: list[dict[str, Any]],
    store: Any,
) -> dict[str, Any]:
    target = _target(message, route, context_ids, rows)
    if target is None:
        return _reply(
            f"Which campaign should I duplicate? {_names(rows) or 'There are none yet.'}",
            section=ops.SECTION_CAMPAIGNS,
        )
    slug = str(target["slug"])
    name = str(target.get("name") or slug)
    step = ops.make(
        "duplicate_campaign",
        summary=f"Duplicate \u201c{name}\u201d",
        detail=(
            "A new draft on the same list and template \u2014 the source row is "
            "never written"
        ),
        touches="one new draft campaign row",
        leaves=f"\u201c{name}\u201d, its list and its template",
        icon="\u29c9",
        source=slug,
    )
    return _plan_result(
        (
            "A duplicate is a new binding: same list, same template, a fresh "
            "draft. Nothing is sent."
        ),
        [step],
        note=(
            "Shared, not copied. The duplicate and the original point at the "
            "same list and the same template file, so an edit to either is "
            "visible to both."
        ),
        section=ops.SECTION_CAMPAIGNS,
        apply_label="Duplicate campaign",
    )


def _rename(
    message: str,
    route: str,
    context_ids: Iterable[str],
    rows: list[dict[str, Any]],
    store: Any,
) -> dict[str, Any]:
    wanted = ""
    match = re.search(r"\b(?:to|as|call it)\s+(.+)$", message, re.IGNORECASE)
    if match:
        wanted = _clean(match.group(1)).strip(" .\"'\u201c\u201d")
    target = _target(message, route, context_ids, rows)
    if target is None:
        return _reply(
            f"Which campaign should I rename? {_names(rows) or 'There are none yet.'}",
            section=ops.SECTION_CAMPAIGNS,
        )
    if not wanted:
        return _reply(
            "Rename it to what? Say \u201crename this campaign to \u2026\u201d.",
            section=ops.SECTION_CAMPAIGNS,
        )
    slug = str(target["slug"])
    previous = str(target.get("name") or slug)
    step = ops.make(
        "rename_campaign",
        summary=f"Rename \u201c{previous}\u201d to \u201c{wanted}\u201d",
        detail=(
            "The list and the template keep their names \u2014 they were never "
            "the same object"
        ),
        touches="the campaign's name only",
        leaves=f"the bound list, the bound template and \u201c{previous}\u201d's slug",
        icon="\u270e",
        campaign=slug,
        name=wanted,
        previous_name=previous,
    )
    return _plan_result(
        "The campaign gets a new name; the list and the template keep theirs.",
        [step],
        section=ops.SECTION_CAMPAIGNS,
        apply_label="Rename campaign",
    )


def _interval_seconds(message: str) -> int:
    match = _INTERVAL.search(message)
    if match is None:
        return 0
    amount = int(match.group(1))
    unit = match.group(2).lower()
    if unit.startswith("h"):
        return amount * 3600
    if unit.startswith("m"):
        return amount * 60
    return amount


def _change_interval(
    message: str,
    route: str,
    context_ids: Iterable[str],
    rows: list[dict[str, Any]],
    store: Any,
) -> dict[str, Any]:
    seconds = _interval_seconds(message)
    if seconds < pipeline.MIN_INTERVAL:
        return _reply(
            (
                f"The interval has to be at least {pipeline.MIN_INTERVAL} seconds. "
                "Say \u201c5 minutes\u201d or \u201c600 seconds\u201d."
            ),
            section=ops.SECTION_CAMPAIGNS,
        )
    target = _target(message, route, context_ids, rows)
    if target is None:
        return _reply(
            (
                "Which campaign's pace should I change? Open it, or name it: "
                f"{_names(rows) or 'there are none yet'}."
            ),
            section=ops.SECTION_CAMPAIGNS,
        )
    slug = str(target["slug"])
    name = str(target.get("name") or slug)
    card = _card(store, slug)
    delivery = dict(card.get("delivery") or {})
    if _start_is_past(delivery):
        return _reply(
            (
                f"\u201c{name}\u201d has already started, so its start date is in the "
                "past and the pace form would refuse to save it. Change the pace "
                "on the campaign's Delivery tab instead."
            ),
            section=ops.SECTION_CAMPAIGNS,
        )
    previous = {
        "interval_seconds": int(
            delivery.get("interval_seconds") or pipeline.DEFAULT_INTERVAL
        ),
        "window_start": str(delivery.get("window_start") or pipeline.DEFAULT_WINDOW[0]),
        "window_end": str(delivery.get("window_end") or pipeline.DEFAULT_WINDOW[1]),
        "start_at": _start_value(delivery),
    }
    step = ops.make(
        "set_delivery",
        summary=(
            f"Interval {seconds} s for \u201c{name}\u201d"
            if delivery.get("interval_seconds")
            else f"Interval {seconds} s"
        ),
        detail=(
            f"Was {pipeline.human_interval(previous['interval_seconds'])}; "
            f"now {pipeline.human_interval(seconds)}. Nothing is queued."
        ),
        touches="the campaign's delivery pace",
        leaves="every send, approval and state field",
        icon="\u23f1",
        campaign=slug,
        interval_seconds=seconds,
        window_start=previous["window_start"],
        window_end=previous["window_end"],
        previous=previous,
    )
    return _plan_result(
        f"Saving {pipeline.human_interval(seconds)} as the pace for \u201c{name}\u201d.",
        [step],
        section=ops.SECTION_CAMPAIGNS,
        apply_label="Save pace",
    )


def _add_people(
    message: str,
    route: str,
    context_ids: Iterable[str],
    rows: list[dict[str, Any]],
    store: Any,
    people: Any,
) -> dict[str, Any]:
    emails = [address.lower() for address in _EMAIL.findall(message)]
    if not emails:
        return _reply(
            (
                "Paste the addresses (or names and addresses) and I will check "
                "them against the roster before adding anyone."
            ),
            section=ops.SECTION_CAMPAIGNS,
        )
    target = _target(message, route, context_ids, rows)
    if target is None:
        return _reply(
            (
                "Which campaign's list should they join? Open the campaign, or "
                f"name it: {_names(rows) or 'there are none yet'}."
            ),
            section=ops.SECTION_CAMPAIGNS,
        )
    slug = str(target["slug"])
    name = str(target.get("name") or slug)
    matched: list[dict[str, Any]] = []
    unknown: list[str] = []
    seen: set[str] = set()
    if people is not None:
        for address in emails:
            if address in seen:
                continue
            seen.add(address)
            try:
                person = people.find_for_import(email=address)
            except Exception:
                person = None
            if person is None:
                unknown.append(address)
                continue
            matched.append(
                {
                    "kind": "person",
                    "id": str(person.get("id")),
                    "name": str(person.get("name") or address),
                }
            )
    if not matched:
        found = ", ".join(unknown) or "those addresses"
        return _reply(
            (
                f"I could not find {found} on the roster, and a campaign list "
                "stores roster ids, not copies. Add them to the roster first."
            ),
            section=ops.SECTION_CAMPAIGNS,
        )
    step = ops.make(
        "add_people",
        summary=f"Add {len(matched)} people to \u201c{name}\u201d",
        detail=(
            "Matched on the roster"
            + (f"; {len(unknown)} not found and left out" if unknown else "")
        ),
        touches=f"{len(matched)} member references on the campaign's list",
        leaves="the roster rows and every other campaign",
        icon="+",
        campaign=slug,
        people=matched,
    )
    text = f"{len(matched)} matched on the roster"
    if unknown:
        text += f"; {len(unknown)} not found: {', '.join(unknown)}"
    return _plan_result(
        f"{text}. Nothing is added until you press Apply.",
        [step],
        section=ops.SECTION_CAMPAIGNS,
        apply_label="Add people",
    )


def _answer_asked(
    message: str,
    route: str,
    context_ids: Iterable[str],
    rows: list[dict[str, Any]],
    store: Any,
) -> dict[str, Any]:
    target = _target(message, route, context_ids, rows)
    if target is None:
        return _reply(
            (
                "Open a campaign and ask again \u2014 I answer that per campaign. "
                f"Campaigns: {_names(rows) or 'none yet'}."
            ),
            section=ops.SECTION_CAMPAIGNS,
        )
    slug = str(target["slug"])
    name = str(target.get("name") or slug)
    if store is None:
        return _reply(
            f"I cannot read \u201c{name}\u201d right now.", section=ops.SECTION_CAMPAIGNS
        )
    try:
        view = store.audience(slug) or {}
    except Exception:
        view = {}
    audience = int(view.get("audience") or 0)
    will_send = int(view.get("will_send") or 0)
    contacted = int((view.get("skipped") or {}).get("contacted") or 0)
    if not audience:
        return _reply(
            f"\u201c{name}\u201d has no one on its list yet.",
            section=ops.SECTION_CAMPAIGNS,
        )
    text = (
        f"On \u201c{name}\u201d, {will_send} of {audience} people have not been "
        "emailed yet."
    )
    if contacted:
        text += f" {contacted} were skipped because they already got a campaign this season."
    return _reply(text, section=ops.SECTION_CAMPAIGNS)


# ---------------------------------------------------------------------------
# The optional model (opt-in; validates, never trusts)
# ---------------------------------------------------------------------------


def model_configured() -> bool:
    """True only when ``SGC_LLM_URL`` is set in the environment."""
    return bool(os.environ.get(LLM_URL_ENV, "").strip())


def _model_prompt(section: str) -> str:
    lines = [
        "You plan record changes for the Seattle GiveCamp console.",
        f"The person is on {section_label(section) or 'an unknown screen'}.",
        "Answer with JSON only: {\"reply\": string, \"plan\": [step, ...]}.",
        "A plan step is {\"op\": name, plus that op's parameters}.",
        "Allowed operations and their parameters:",
    ]
    for name, spec in ops.OP_SPECS.items():
        lines.append(
            f"- {name}: {', '.join(spec.params)} ({spec.endpoint})"
        )
    lines.extend(
        [
            "Never propose send, submit, post_channel or approve: those are",
            "human actions and will be refused. Prefer few steps.",
            "If the request is only a question, return an empty plan.",
        ]
    )
    return "\n".join(lines)


def ask_model(message: str, *, route: str, section: str) -> Optional[dict[str, Any]]:
    """One model call, or ``None`` when it is not configured or unreachable.

    The URL and the key come from the environment at call time; nothing is
    written to a file and a missing key is simply no authorization header.
    """
    url = os.environ.get(LLM_URL_ENV, "").strip()
    if not url:
        return None
    key = os.environ.get(LLM_KEY_ENV, "").strip()
    model = os.environ.get(LLM_MODEL_ENV, "").strip() or "default"
    headers = {"content-type": "application/json"}
    if key:
        headers["authorization"] = f"Bearer {key}"
    payload = {
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": _model_prompt(section)},
            {"role": "user", "content": message},
        ],
    }
    try:
        response = httpx.post(url, json=payload, headers=headers, timeout=LLM_TIMEOUT)
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        data = json.loads(content)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


# ---------------------------------------------------------------------------
# The one entry point
# ---------------------------------------------------------------------------


def plan(
    message: str,
    *,
    route: str = "",
    store: Any = None,
    people: Any = None,
    context_ids: Iterable[str] = (),
) -> dict[str, Any]:
    """Turn *message* into ``{reply, plan?, note?, ...}`` or an honest answer.

    Raises :class:`sgc.assistant.guards.GuardError` for a request to send,
    submit, post or approve (HTTP 422, "that is a human action"), and for a
    model answer that fails the allowlist or the op schema.
    """
    text = _clean(message)
    section = ops.section_for_route(route)
    _refuse_human_actions(text)
    if _CAPABILITY_QUESTION.search(text):
        return _reply(capabilities_reply(section), section=section)
    if model_configured():
        proposed = ask_model(text, route=route, section=section)
        if proposed is not None:
            raw_steps = proposed.get("plan") or []
            reply = _clean(proposed.get("reply")) or capabilities_reply(
                section, refusal=True
            )
            if not raw_steps:
                return _reply(reply, section=section)
            steps = guards.validate_plan(raw_steps, route=route)
            return _plan_result(
                reply,
                steps,
                note=_clean(proposed.get("note")) or _generic_note(steps),
                section=section,
            )
    if section != ops.SECTION_CAMPAIGNS:
        return _reply(capabilities_reply(section, refusal=True), section=section)
    rows = _rows(store)
    if _DELETE.search(text) and ("campaign" in text.lower() or _match(text, rows)):
        return _delete(text, route, context_ids, rows, store)
    if _RENAME.search(text) and ("campaign" in text.lower() or _match(text, rows)):
        return _rename(text, route, context_ids, rows, store)
    if _DUPLICATE.search(text) and (
        "campaign" in text.lower() or _match(text, rows)
    ):
        return _duplicate(text, route, context_ids, rows, store)
    if _NEW.search(text) and "campaign" in text.lower():
        return _new_campaign(text, route, context_ids, rows, store)
    if _INTERVAL.search(text) and _INTERVAL_HINT.search(text):
        return _change_interval(text, route, context_ids, rows, store)
    if re.search(r"\b(add|include|import)\b", text, re.I) and re.search(
        r"\b(people|person|email|address|roster)\b", text, re.I
    ):
        return _add_people(text, route, context_ids, rows, store, people)
    if _ASKED.search(text):
        return _answer_asked(text, route, context_ids, rows, store)
    return _reply(capabilities_reply(section, refusal=True), section=section)


def _generic_note(steps: Iterable[Mapping[str, Any]]) -> str:
    names = {str(step.get("op") or "") for step in steps}
    if "delete_campaign" in names:
        return (
            "Deleting a campaign never deletes its list or template. This cannot "
            "be undone."
        )
    if names & {"copy_list_from", "copy_template_from"}:
        return (
            "Copies, not links. The new campaign owns the copies; the source "
            "campaign is not changed."
        )
    return ""


__all__ = [
    "CAPABILITIES",
    "HUMAN_ACTION",
    "SECTION_LABELS",
    "ask_model",
    "capabilities",
    "capabilities_reply",
    "model_configured",
    "plan",
    "section_label",
]
