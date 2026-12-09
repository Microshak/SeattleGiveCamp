"""Repository for the ``campaigns`` collection.

A campaign is a binding: a list, a template and a delivery pace (PRD 43).  The
four verbs (:func:`create_campaign`, :func:`rename_campaign`,
:func:`duplicate_campaign`, :func:`delete_campaign`) each write exactly one
``runs`` row with ``params.by == "local"`` and the resulting slug.  They raise
:class:`CampaignError`; routes translate its ``http_status`` and never write.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable, Optional

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from sgc.db import get_db
from sgc.enums import CAMPAIGN_KINDS, CAMPAIGN_STATUS, PIPELINE_STATES
from sgc.normalize import slugify
from sgc.repo._util import utcnow

#: The user every console mutation is recorded as.  There is no auth.
ACTING_USER = "local"

#: Fields a create/duplicate row may carry besides the required identity ones.
_OPTIONAL_FIELDS = (
    "list_id",
    "list_name",
    "template_id",
    "template_name",
    "delivery",
    "goal",
    "goal_amount",
    "signup_url",
    "utm_campaign",
    "sender",
    "email_defaults",
    "audience",
    "members",
    "legacy_sheet_ids",
)


class CampaignError(Exception):
    """A campaign verb refused to run.

    ``code`` is stable and is what the route and tests branch on; the message is
    the sentence a person reads.  ``http_status`` maps the code once, here.
    """

    HTTP_STATUS = {
        "not_found": 404,
        "duplicate_slug": 409,
        "confirmation_required": 409,
    }

    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        self.http_status = self.HTTP_STATUS.get(code, 422)
        super().__init__(message or code)


def _coll():
    return get_db()["campaigns"]


def _record(
    kind: str,
    slug: str,
    *,
    counts: Optional[dict[str, Any]] = None,
    **extra: Any,
) -> None:
    """Write exactly one ``runs`` row for a finished verb."""
    from sgc.repo import runs

    params: dict[str, Any] = {"by": ACTING_USER, "slug": slug}
    params.update({key: value for key, value in extra.items() if value is not None})
    run_id = runs.start_run(kind, params)
    runs.finish_run(run_id, "ok", counts=counts or {"campaigns": 1})


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _year(value: Any) -> int:
    if value in (None, ""):
        return datetime.now(timezone.utc).year
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        raise CampaignError("invalid_year", f"{value!r} is not a year.") from None


def get_campaign(slug: str) -> Optional[dict[str, Any]]:
    return _coll().find_one({"slug": slug})


def upsert_campaign(doc: dict[str, Any]) -> ObjectId:
    """Insert or update a campaign by ``slug``; returns its ``_id``."""
    if not doc.get("slug"):
        raise ValueError("campaign doc requires a slug")
    now = utcnow()
    payload = {k: v for k, v in doc.items() if k not in ("_id", "created_at", "updated_at")}
    payload["updated_at"] = now
    payload["schema_version"] = 1
    result = _coll().update_one(
        {"slug": doc["slug"]},
        {"$set": payload, "$setOnInsert": {"created_at": now}},
        upsert=True,
    )
    if result.upserted_id is not None:
        return result.upserted_id
    existing = _coll().find_one({"slug": doc["slug"]}, {"_id": 1})
    if existing is None:  # pragma: no cover - defensive
        raise RuntimeError(f"campaign {doc['slug']!r} vanished during upsert")
    return existing["_id"]


def list_campaigns(
    status: Optional[str] = None, *, kind: Optional[str] = None
) -> list[dict[str, Any]]:
    """Campaigns, optionally narrowed by status and/or kind.

    ``status`` stays the first positional argument because ``python -m sgc.cli
    campaign list`` passes it positionally; ``kind`` is the PRD 43 addition.
    """
    query: dict[str, Any] = {}
    if status:
        query["status"] = status
    if kind:
        query["kind"] = kind
    return list(_coll().find(query).sort([("year", -1), ("slug", 1)]))


def create_campaign(doc: dict[str, Any]) -> dict[str, Any]:
    """Insert one campaign; a slug that already exists raises ``duplicate_slug``."""
    name = _clean(doc.get("name"))
    if not name:
        raise CampaignError("invalid_name", "A campaign needs a name.")
    slug = _clean(doc.get("slug")) or slugify(name)
    if not slug:
        raise CampaignError(
            "invalid_slug", "The name cannot produce a slug; pass one explicitly."
        )
    kind = _clean(doc.get("kind"))
    if kind not in CAMPAIGN_KINDS:
        raise CampaignError("invalid_kind", "Choose a campaign kind.")
    status = _clean(doc.get("status")) or "draft"
    if status not in CAMPAIGN_STATUS:
        raise CampaignError("invalid_status", f"{status!r} is not a campaign status.")
    if _coll().find_one({"slug": slug}) is not None:
        raise CampaignError(
            "duplicate_slug",
            f"A campaign with the slug {slug!r} already exists. Pick another name.",
        )

    now = utcnow()
    payload: dict[str, Any] = {
        "slug": slug,
        "name": name,
        "kind": kind,
        "status": status,
        "state": "draft",
        "year": _year(doc.get("year")),
        "created_at": now,
        "updated_at": now,
        "schema_version": 1,
    }
    for key in _OPTIONAL_FIELDS:
        value = doc.get(key)
        if value not in (None, ""):
            payload[key] = value
    try:
        _coll().insert_one(payload)
    except DuplicateKeyError:
        raise CampaignError(
            "duplicate_slug",
            f"A campaign with the slug {slug!r} already exists. Pick another name.",
        ) from None
    _record("campaign.create", slug, counts={"campaigns_created": 1})
    return get_campaign(slug) or payload


def rename_campaign(slug: str, name: str) -> dict[str, Any]:
    """Change only ``name``; the bound list and template keep their own names."""
    clean = _clean(name)
    if not clean:
        raise CampaignError("invalid_name", "A campaign needs a name.")
    if get_campaign(slug) is None:
        raise CampaignError("not_found", f"No campaign has the slug {slug!r}.")
    _coll().update_one(
        {"slug": slug}, {"$set": {"name": clean, "updated_at": utcnow()}}
    )
    _record("campaign.rename", slug, counts={"campaigns_renamed": 1})
    updated = get_campaign(slug)
    if updated is None:  # pragma: no cover - the update just matched this slug
        raise CampaignError("not_found", f"No campaign has the slug {slug!r}.")
    return updated


def _copy_slug(base: str) -> str:
    """``<slug>-copy``, or ``<slug>-copy-2`` … when that is taken."""
    candidate = f"{base}-copy"
    if _coll().find_one({"slug": candidate}) is None:
        return candidate
    for number in range(2, 1000):
        candidate = f"{base}-copy-{number}"
        if _coll().find_one({"slug": candidate}) is None:
            return candidate
    raise CampaignError("duplicate_slug", "Too many copies of this campaign.")


def duplicate_campaign(slug: str) -> str:
    """Copy the row onto the same list and template; returns the new slug.

    This is a new binding, never a deep copy: the source row is read, never
    written, and the copy starts as a ``draft``.
    """
    source = get_campaign(slug)
    if source is None:
        raise CampaignError("not_found", f"No campaign has the slug {slug!r}.")
    new_slug = _copy_slug(slug)
    now = utcnow()
    payload = {
        key: value
        for key, value in source.items()
        if key not in ("_id", "created_at", "updated_at")
    }
    payload.update(
        {
            "slug": new_slug,
            "status": "draft",
            "state": "draft",
            "created_at": now,
            "updated_at": now,
            "schema_version": 1,
        }
    )
    _coll().insert_one(payload)
    _record(
        "campaign.duplicate",
        new_slug,
        counts={"campaigns_created": 1},
        source=slug,
    )
    return new_slug


def delete_campaign(slug: str, *, confirm: bool = False) -> dict[str, Any]:
    """Delete the campaign and its ``outreach`` rows; return what was removed.

    ``confirm=False`` refuses, like :func:`sgc.schema.drop_all`: a caller must
    pass the explicit confirmation the screen collected.  The list record
    (``settings`` → ``list:<id>``) and its member ids are deliberately untouched
    (PRD 43 §7.4, closed by PRD 44), as are the roster rows those ids point at.
    """
    from sgc.repo import outreach

    if not confirm:
        raise CampaignError(
            "confirmation_required", "Delete needs an explicit confirmation."
        )
    source = get_campaign(slug)
    if source is None:
        raise CampaignError("not_found", f"No campaign has the slug {slug!r}.")
    sends = outreach.delete_for_campaign(slug, source.get("_id"))
    _coll().delete_one({"slug": slug})
    _record("campaign.delete", slug, counts={"campaigns_deleted": 1, "sends_deleted": sends})
    return {"slug": slug, "name": _clean(source.get("name")), "sends": sends}


LIST_KEY_PREFIX = "list:"
TEMPLATE_KEY_PREFIX = "template:"


def get_list(list_id: str) -> Optional[dict[str, Any]]:
    """The durable list record for *list_id*, or ``None`` (PRD 44).

    The nine collections have no ``lists`` collection.  A list record is a
    ``settings`` document under ``list:<id>``: it carries the list's name,
    provenance and member ids, so it survives a campaign delete even though the
    campaign's own working copy of ``members[]`` goes with the row.
    """
    from sgc.repo import settings as settings_repo

    clean = _clean(list_id)
    if not clean:
        return None
    value = settings_repo.get_setting(f"{LIST_KEY_PREFIX}{clean}")
    return dict(value) if isinstance(value, dict) else None


def save_list(
    list_id: str,
    name: str,
    *,
    source: str = "manual",
    campaign_slug: str = "",
    members: Optional[Iterable[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Create or update the list record; its first build time and source stay."""
    from sgc.repo import settings as settings_repo

    clean_id = _clean(list_id)
    if not clean_id:
        raise CampaignError("invalid_list", "A list needs an id.")
    clean_name = _clean(name) or clean_id
    existing = get_list(clean_id) or {}
    record = dict(existing)
    record.update({"id": clean_id, "name": clean_name})
    if not _clean(record.get("source")):
        record["source"] = _clean(source) or "manual"
    if campaign_slug:
        record["campaign_slug"] = campaign_slug
    if members is not None:
        record["members"] = [
            {"kind": _clean(item.get("kind")), "id": item.get("id")}
            for item in members
            if isinstance(item, dict) and item.get("id") not in (None, "")
        ]
    record.setdefault("built_at", utcnow())
    settings_repo.set_setting(f"{LIST_KEY_PREFIX}{clean_id}", record)
    return record


def set_audience(
    slug: str,
    members: Iterable[dict[str, Any]],
    *,
    list_id: Optional[str] = None,
    list_name: Optional[str] = None,
) -> dict[str, Any]:
    """Write the campaign's materialised membership (PRD 44's list model)."""
    values: dict[str, Any] = {
        "members": [
            {"kind": _clean(item.get("kind")), "id": item.get("id")}
            for item in members
            if isinstance(item, dict) and item.get("id") not in (None, "")
        ],
        "updated_at": utcnow(),
    }
    if list_id:
        values["list_id"] = _clean(list_id)
    if list_name:
        values["list_name"] = _clean(list_name)
    result = _coll().update_one({"slug": slug}, {"$set": values})
    if not result.matched_count:
        raise CampaignError("not_found", f"No campaign has the slug {slug!r}.")
    updated = get_campaign(slug)
    if updated is None:  # pragma: no cover - the update just matched this slug
        raise CampaignError("not_found", f"No campaign has the slug {slug!r}.")
    return updated


def count_for_list(list_id: str) -> int:
    """How many campaigns currently bind this list id."""
    clean = _clean(list_id)
    return _coll().count_documents({"list_id": clean}) if clean else 0


# ---------------------------------------------------------------------------
# Pipeline writes (PRD 46)
# ---------------------------------------------------------------------------


def set_delivery(slug: str, delivery: dict[str, Any]) -> dict[str, Any]:
    """Replace the campaign's ``delivery`` pace (the route validates it first)."""
    if not isinstance(delivery, dict):
        raise CampaignError("invalid_delivery", "A delivery pace must be an object.")
    values = {
        "delivery": dict(delivery),
        "updated_at": utcnow(),
    }
    result = _coll().update_one({"slug": slug}, {"$set": values})
    if not result.matched_count:
        raise CampaignError("not_found", f"No campaign has the slug {slug!r}.")
    updated = get_campaign(slug)
    if updated is None:  # pragma: no cover - the update just matched this slug
        raise CampaignError("not_found", f"No campaign has the slug {slug!r}.")
    return updated


def set_state(slug: str, state: str) -> dict[str, Any]:
    """Write one pipeline state.

    The legal transition is owned by :func:`sgc.pipeline.can_transition`; the
    route and the worker call it before this write.  This function only refuses
    a value that is not a pipeline state at all.
    """
    clean = _clean(state)
    if clean not in PIPELINE_STATES:
        raise CampaignError("invalid_state", f"{state!r} is not a campaign state.")
    result = _coll().update_one(
        {"slug": slug}, {"$set": {"state": clean, "updated_at": utcnow()}}
    )
    if not result.matched_count:
        raise CampaignError("not_found", f"No campaign has the slug {slug!r}.")
    updated = get_campaign(slug)
    if updated is None:  # pragma: no cover - the update just matched this slug
        raise CampaignError("not_found", f"No campaign has the slug {slug!r}.")
    return updated


# ---------------------------------------------------------------------------
# Durable template records (PRD 45)
#
# A template is a file in ``GMailer/email``; the file is the content and the
# sender reads it directly.  The console also keeps a small record under
# ``settings`` → ``template:<id>``, following the ``list:<id>`` precedent from
# PRD 44 rather than inventing a tenth collection.  The record carries the
# display name and the file name, so a template can still be named after the
# campaign that bound it is gone.
# ---------------------------------------------------------------------------


def get_template_record(template_id: str) -> Optional[dict[str, Any]]:
    """The durable record for *template_id*, or ``None`` when never bound/saved."""
    from sgc.repo import settings as settings_repo

    clean = _clean(template_id)
    if not clean:
        return None
    value = settings_repo.get_setting(f"{TEMPLATE_KEY_PREFIX}{clean}")
    return dict(value) if isinstance(value, dict) else None


def save_template_record(
    template_id: str, name: str = "", *, file: str = ""
) -> dict[str, Any]:
    """Create or update the ``template:<id>`` record; the file is not touched."""
    from sgc.repo import settings as settings_repo

    clean_id = _clean(template_id)
    if not clean_id:
        raise CampaignError("invalid_template", "A template needs an id.")
    existing = get_template_record(clean_id) or {}
    record = dict(existing)
    record.update(
        {
            "id": clean_id,
            "name": _clean(name) or _clean(existing.get("name")) or clean_id,
            "file": _clean(file)
            or _clean(existing.get("file"))
            or f"{clean_id}.html",
        }
    )
    record.setdefault("created_at", utcnow())
    record["updated_at"] = utcnow()
    settings_repo.set_setting(f"{TEMPLATE_KEY_PREFIX}{clean_id}", record)
    return record


def count_for_template(template_id: str) -> int:
    """How many campaigns currently bind this template id."""
    clean = _clean(template_id)
    return _coll().count_documents({"template_id": clean}) if clean else 0


def set_template(
    slug: str,
    template_id: str,
    template_name: str = "",
    *,
    subject: Optional[str] = None,
) -> dict[str, Any]:
    """Bind a template (and optionally a subject) to one campaign.

    ``subject=None`` leaves the stored subject alone; ``subject=""`` clears it.
    The template file and its record are never touched here.
    """
    row = get_campaign(slug)
    if row is None:
        raise CampaignError("not_found", f"No campaign has the slug {slug!r}.")
    values: dict[str, Any] = {
        "template_id": _clean(template_id),
        "template_name": _clean(template_name) or _clean(template_id),
        "updated_at": utcnow(),
    }
    if subject is not None:
        defaults = dict(row.get("email_defaults") or {})
        defaults["subject"] = _clean(subject)
        values["email_defaults"] = defaults
    result = _coll().update_one({"slug": slug}, {"$set": values})
    if not result.matched_count:  # pragma: no cover - the row was just read
        raise CampaignError("not_found", f"No campaign has the slug {slug!r}.")
    updated = get_campaign(slug)
    if updated is None:  # pragma: no cover - the update just matched this slug
        raise CampaignError("not_found", f"No campaign has the slug {slug!r}.")
    return updated


def campaign_references(slug: str) -> dict[str, Any]:
    """What one campaign uses: its list, its template and its send records.

    There is no list or template collection in the nine, so the labels come
    from the campaign row (``list_name`` / ``template_name``) and the durable
    list record.  A campaign with ``members[]`` counts that materialised list;
    an older row falls back to its audience rules.
    """
    from sgc.repo import organizations as orgs_repo
    from sgc.repo import outreach
    from sgc.repo import people as people_repo

    row = get_campaign(slug)
    if row is None:
        raise CampaignError("not_found", f"No campaign has the slug {slug!r}.")

    audience = row.get("audience") or {}
    roles = [role for role in audience.get("roles") or [] if role]
    kinds = [kind for kind in audience.get("kinds") or [] if kind]
    # PRD 44: once a campaign has a materialised member list, that is its
    # audience.  Campaigns imported before the editor existed keep the
    # audience-rule count as an honest fallback.
    if isinstance(row.get("members"), list):
        audience_count = len(row["members"])
    else:
        people_count = sum(people_repo.count_people(role=role) for role in roles)
        orgs_count = sum(orgs_repo.count_orgs(kind=kind) for kind in kinds)
        audience_count = people_count + orgs_count

    list_id = _clean(row.get("list_id"))
    template_id = _clean(row.get("template_id"))
    return {
        "campaign": row,
        "sends": outreach.count_for_campaigns([slug]),
        "list": {
            "id": list_id,
            "name": _clean(row.get("list_name")) or list_id,
            "people": audience_count,
            "has": bool(list_id),
        },
        "template": {
            "id": template_id,
            "name": _clean(row.get("template_name")) or template_id,
            "has": bool(template_id),
        },
    }


def slugs_for_kind(kind: str) -> list[str]:
    """Campaign slugs whose audience names an organization kind."""
    rows = _coll().find({"audience.kinds": kind}, {"slug": 1})
    return [str(row["slug"]) for row in rows if row.get("slug")]


def slugs_for_roles(roles: Iterable[str]) -> list[str]:
    """Campaign slugs whose audience names any of a person's roles."""
    wanted = [role for role in roles if role]
    if not wanted:
        return []
    rows = _coll().find({"audience.roles": {"$in": wanted}}, {"slug": 1})
    return [str(row["slug"]) for row in rows if row.get("slug")]


def list_for_roles(roles: Iterable[str]) -> list[dict[str, Any]]:
    """Campaigns that target any of *roles*, for the delete confirm screen."""
    wanted = [role for role in roles if role]
    if not wanted:
        return []
    return list(
        _coll()
        .find({"audience.roles": {"$in": wanted}}, {"slug": 1, "name": 1, "year": 1})
        .sort([("year", -1), ("slug", 1)])
    )


def list_for_kind(kind: str) -> list[dict[str, Any]]:
    """Campaigns that target an organization kind."""
    return list(
        _coll()
        .find({"audience.kinds": kind}, {"slug": 1, "name": 1, "year": 1})
        .sort([("year", -1), ("slug", 1)])
    )


__all__ = [
    "CampaignError",
    "LIST_KEY_PREFIX",
    "TEMPLATE_KEY_PREFIX",
    "campaign_references",
    "count_for_list",
    "count_for_template",
    "create_campaign",
    "delete_campaign",
    "duplicate_campaign",
    "get_campaign",
    "get_list",
    "get_template_record",
    "list_campaigns",
    "list_for_kind",
    "list_for_roles",
    "rename_campaign",
    "save_list",
    "save_template_record",
    "set_audience",
    "set_delivery",
    "set_state",
    "set_template",
    "slugs_for_kind",
    "slugs_for_roles",
    "upsert_campaign",
]
