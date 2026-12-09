"""The only place collections, validators and indexes are defined.

``python -m sgc.cli schema apply`` creates the collections from
``docs/mongo-migration/02-target-schema.md``.  Later PRDs may add repository
helpers and, when their PRD needs a field, add that field here and re-run
``schema apply``; they must not add collections or indexes without a PRD that
names the collection.  PRD 50 adds the tenth, ``grants``; PRD 51 adds the
eleventh, ``sponsorship_agreements``.

The module is pure data + two functions (:func:`apply`, :func:`check`); it never
creates a client of its own.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Optional, Sequence

from pymongo.database import Database
from pymongo.errors import CollectionInvalid, OperationFailure

from sgc.enums import (
    ALL_PIPELINE_STAGES,
    BENEFIT_KEYS,
    CAMPAIGN_KINDS,
    CAMPAIGN_STATUS,
    CHANNEL_PLATFORMS,
    CHANNEL_STATUS,
    EMAIL_STATUS,
    FORM_STATUS,
    GRANT_KINDS,
    GRANT_STATUS,
    ORG_KINDS,
    OUTREACH_CHANNELS,
    OUTREACH_STATUS,
    PEOPLE_ROLES,
    PHONE_SOURCES,
    PHONE_STATUS,
    PIPELINE_STATES,
    RUN_KINDS,
    RUN_STATUS,
    SUPPRESSION_REASONS,
)

SCHEMA_VERSION = 1


@dataclass(frozen=True)
class IndexSpec:
    """One index; ``name`` is stable and must match the schema document."""

    keys: tuple[tuple[str, int], ...]
    name: str
    unique: bool = False
    sparse: bool = False
    partial: Optional[Mapping[str, Any]] = None


@dataclass(frozen=True)
class CollectionSpec:
    """A collection's validator, indexes and enums."""

    name: str
    validator: dict[str, Any]
    indexes: tuple[IndexSpec, ...]
    enums: Mapping[str, Sequence[str]] = field(default_factory=dict)


@dataclass
class ApplyReport:
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    indexes: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


@dataclass
class CheckReport:
    ok: bool
    collections: dict[str, dict[str, Any]]
    problems: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Validator building blocks
# ---------------------------------------------------------------------------


def _enum(values: Sequence[str]) -> dict[str, Any]:
    return {"enum": list(values)}


def _str(**extra: Any) -> dict[str, Any]:
    return {"bsonType": "string", **extra}


def _int(**extra: Any) -> dict[str, Any]:
    return {"bsonType": "int", **extra}


def _bool() -> dict[str, Any]:
    return {"bsonType": "bool"}


def _date() -> dict[str, Any]:
    return {"bsonType": "date"}


def _date_or_null() -> dict[str, Any]:
    return {"bsonType": ["date", "null"]}


def _object_id_or_null() -> dict[str, Any]:
    return {"bsonType": ["objectId", "null"]}


def _array(items: dict[str, Any]) -> dict[str, Any]:
    return {"bsonType": "array", "items": items}


def _object(
    properties: Mapping[str, Any], *, required: Sequence[str] = (), extra: bool = False
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "bsonType": "object",
        "properties": dict(properties),
        "additionalProperties": extra,
    }
    # MongoDB 8 rejects ``required: []`` outright; omit the keyword instead.
    if required:
        out["required"] = list(required)
    return out


ENVELOPE_PROPERTIES = {
    "created_at": _date(),
    "updated_at": _date(),
    "schema_version": _int(minimum=1),
    "legacy": _array(
        _object(
            {
                "sheet_id": _str(),
                "tab": _str(),
                "row": _int(minimum=1),
                "key": _str(),
            },
            required=("sheet_id", "tab", "row", "key"),
            extra=True,
        )
    ),
}

LEGACY_REQUIRED = ("created_at", "updated_at", "schema_version")


def _jsonschema(
    properties: Mapping[str, Any],
    *,
    required: Sequence[str],
    extra: bool = False,
    with_legacy: bool = True,
) -> dict[str, Any]:
    props = {"_id": {"bsonType": "objectId"}}
    props.update(properties)
    if with_legacy:
        props.update(ENVELOPE_PROPERTIES)
    req = list(required) + list(LEGACY_REQUIRED)
    return {
        "$jsonSchema": {
            "bsonType": "object",
            "required": req,
            "properties": props,
            "additionalProperties": extra,
        }
    }


_EMAIL_ITEM = _object(
    {
        "address": _str(),
        "address_normalized": _str(),
        "label": _str(),
        "status": _enum(EMAIL_STATUS),
        "source": _str(),
        "verified_at": _date_or_null(),
        "last_bounced_at": _date_or_null(),
    },
    required=("address", "address_normalized", "status"),
    extra=True,
)

_PHONE_ITEM = _object(
    {
        "e164": _str(),
        "raw": _str(),
        "label": _str(),
        "source": _enum(PHONE_SOURCES),
        "status": _enum(PHONE_STATUS),
    },
    required=("e164", "status"),
    extra=True,
)

_NOTE_ITEM = _object(
    {
        "text": _str(),
        "at": _date_or_null(),
        "by": _str(),
        "source": _str(),
    },
    required=("text",),
    extra=True,
)

#: PRD 51: one promised benefit on a sponsorship agreement.  ``delivered_at``
#: is null until a person ticks it off; ``evidence`` is the URL or file name
#: that proves it, and is required by the route when ticking.
_BENEFIT_ITEM = _object(
    {
        "key": _enum(BENEFIT_KEYS),
        "label": _str(),
        "promised_by": _str(),
        "delivered_at": _date_or_null(),
        "evidence": _str(),
    },
    required=("key",),
    extra=True,
)

_PIPELINE = _object(
    {
        "stage": _enum(ALL_PIPELINE_STAGES),
        "owner": _str(),
        "priority": _int(),
        "last_contacted_at": _date_or_null(),
        "next_action_at": _date_or_null(),
        "best_time": _str(),
    },
    extra=True,
)


# ---------------------------------------------------------------------------
# The eleven collections
# ---------------------------------------------------------------------------

CAMPAIGNS = CollectionSpec(
    name="campaigns",
    validator=_jsonschema(
        {
            "slug": _str(),
            "name": _str(),
            "kind": _enum(CAMPAIGN_KINDS),
            "year": _int(),
            "status": _enum(CAMPAIGN_STATUS),
            # PRD 46: the send pipeline.  ``status`` is the older PRD 43
            # lifecycle field; ``state`` is the queue's state machine.  It is
            # optional so the 11 imported rows (which predate it) still read.
            "state": _enum(PIPELINE_STATES),
            "goal": _object({"metric": _str(), "target": _int()}, extra=True),
            # PRD 43: a campaign is a binding of a list, a template and a pace.
            # ``list_name`` / ``template_name`` are the display labels stored with
            # the binding: the nine collections have no list or template
            # collection yet, so a card can only name what the row itself knows.
            "list_id": _str(),
            "list_name": _str(),
            "template_id": _str(),
            "template_name": _str(),
            "delivery": _object(
                {
                    "interval_seconds": _int(minimum=1),
                    "window_start": _str(),
                    "window_end": _str(),
                    "start_at": _date_or_null(),
                },
                extra=True,
            ),
            "goal_amount": {"bsonType": ["int", "double"], "minimum": 0},
            "signup_url": _str(),
            "utm_campaign": _str(),
            "sender": _object(
                {"from_email": _str(), "from_name": _str(), "reply_to": _str()}, extra=True
            ),
            "email_defaults": _object(
                {
                    "subject": _str(),
                    "template_file": _str(),
                    "attachment_file": _str(),
                    "filter_mode": _str(),
                },
                extra=True,
            ),
            "audience": _object(
                {
                    "kinds": _array(_enum(ORG_KINDS)),
                    "roles": _array(_enum(PEOPLE_ROLES)),
                    "filter": _object({}, extra=True),
                },
                extra=True,
            ),
            # PRD 44: the materialised audience.  A list is a saved set of
            # roster references, not a query: ``{kind: person|org, id}``.  The
            # durable list record lives in ``settings`` (``list:<id>``), so
            # deleting a campaign never deletes the list or its members.
            "members": _array(
                _object(
                    {
                        "kind": _enum(("person", "org")),
                        "id": {"bsonType": ["objectId", "string"]},
                    },
                    required=("kind", "id"),
                )
            ),
            "legacy_sheet_ids": _array(_str()),
        },
        required=("slug", "name", "kind", "year", "status"),
    ),
    indexes=(
        IndexSpec((("slug", 1),), "ix_campaign_slug", unique=True),
        IndexSpec((("year", -1), ("kind", 1)), "ix_campaign_year_kind"),
        IndexSpec((("status", 1),), "ix_campaign_status"),
    ),
    enums={"kind": CAMPAIGN_KINDS, "status": CAMPAIGN_STATUS, "state": PIPELINE_STATES},
)

ORGANIZATIONS = CollectionSpec(
    name="organizations",
    validator=_jsonschema(
        {
            "kind": _enum(ORG_KINDS),
            "name": _str(),
            "name_normalized": _str(),
            "dedupe_key": _str(),
            "slug": _str(),
            "website": _str(),
            "domain_normalized": _str(),
            "emails": _array(_EMAIL_ITEM),
            "phones": _array(_PHONE_ITEM),
            "address": _object(
                {
                    "full": _str(),
                    "street": _str(),
                    "city": _str(),
                    "state": _str(),
                    "zip": _str(),
                    "country": _str(),
                },
                extra=True,
            ),
            "social": _object(
                {"linkedin": _str(), "clutch": _str(), "dnb": _str()}, extra=True
            ),
            "tags": _array(_str()),
            "attributes": _object({}, extra=True),
            "pipeline": _PIPELINE,
            "contact": _object({"name": _str(), "title": _str()}, extra=True),
            "notes": _array(_NOTE_ITEM),
            "do_not_contact": _bool(),
        },
        required=("kind", "name", "name_normalized", "dedupe_key"),
    ),
    indexes=(
        IndexSpec((("kind", 1), ("dedupe_key", 1)), "ix_org_kind_dedupe", unique=True),
        IndexSpec((("emails.address_normalized", 1),), "ix_org_email"),
        IndexSpec((("domain_normalized", 1),), "ix_org_domain", sparse=True),
        IndexSpec((("name_normalized", 1),), "ix_org_name"),
        IndexSpec((("kind", 1), ("pipeline.stage", 1)), "ix_org_kind_stage"),
        IndexSpec(
            (("attributes.charity_id", 1),), "ix_org_charity_id", unique=True, sparse=True
        ),
        IndexSpec((("slug", 1),), "ix_org_slug"),
    ),
    enums={"kind": ORG_KINDS, "emails.status": EMAIL_STATUS, "phones.status": PHONE_STATUS},
)

PEOPLE = CollectionSpec(
    name="people",
    validator=_jsonschema(
        {
            "name": _object({"first": _str(), "last": _str(), "full": _str()}, extra=True),
            "name_normalized": _str(),
            "dedupe_key": _str(),
            "emails": _array(_EMAIL_ITEM),
            "phones": _array(_PHONE_ITEM),
            "roles": _array(_enum(PEOPLE_ROLES)),
            "attributes": _object({}, extra=True),
            "linkedin": _str(),
            "opt_in": _object(
                {"email": _bool(), "source": _str(), "at": _date_or_null()}, extra=True
            ),
            "do_not_contact": _bool(),
        },
        required=("name", "name_normalized", "dedupe_key", "roles"),
    ),
    indexes=(
        IndexSpec((("dedupe_key", 1),), "ix_person_dedupe", unique=True),
        IndexSpec((("emails.address_normalized", 1),), "ix_person_email"),
        IndexSpec((("roles", 1),), "ix_person_roles"),
        IndexSpec((("name_normalized", 1),), "ix_person_name"),
    ),
    enums={"roles": PEOPLE_ROLES},
)

OUTREACH = CollectionSpec(
    name="outreach",
    validator=_jsonschema(
        {
            "event_key": _str(),
            "campaign_id": _object_id_or_null(),
            "campaign_slug": _str(),
            "channel": _enum(OUTREACH_CHANNELS),
            "org_id": _object_id_or_null(),
            "person_id": _object_id_or_null(),
            "org_kind": _str(),
            "recipient": _object(
                {
                    "name": _str(),
                    "email": _str(),
                    "email_normalized": _str(),
                    "phone_e164": _str(),
                    "url": _str(),
                    "handle": _str(),
                },
                extra=True,
            ),
            "status": _enum(OUTREACH_STATUS),
            "at": _date_or_null(),
            "sequence": {"bsonType": ["int", "null"]},
            "actor": _str(),
            "template": _object(
                {
                    "id": _str(),
                    "subject": _str(),
                    "template_file": _str(),
                    "body_hash": _str(),
                },
                extra=True,
            ),
            "message": _object(
                {
                    "provider": _enum(("smtp", "gmail_api", "none")),
                    "message_id": _str(),
                    "thread_id": _str(),
                },
                extra=True,
            ),
            "meta": _object({}, extra=True),
            "repeat_count": _int(minimum=1),
            "merged_legacy": _array(_object({}, extra=True)),
        },
        required=("event_key", "campaign_slug", "channel", "status"),
    ),
    indexes=(
        IndexSpec((("event_key", 1),), "ix_outreach_event_key", unique=True),
        IndexSpec(
            (("recipient.email_normalized", 1), ("at", -1)), "ix_outreach_email_at"
        ),
        IndexSpec(
            (("campaign_slug", 1), ("status", 1), ("at", -1)),
            "ix_outreach_campaign_status_at",
        ),
        IndexSpec((("org_id", 1), ("at", -1)), "ix_outreach_org_at", sparse=True),
        IndexSpec((("person_id", 1), ("at", -1)), "ix_outreach_person_at", sparse=True),
        IndexSpec((("channel", 1), ("at", -1)), "ix_outreach_channel_at"),
    ),
    enums={"channel": OUTREACH_CHANNELS, "status": OUTREACH_STATUS},
)

SUPPRESSIONS = CollectionSpec(
    name="suppressions",
    validator=_jsonschema(
        {
            "email_normalized": _str(),
            "reason": _enum(SUPPRESSION_REASONS),
            "detail": _str(),
            "source": _str(),
            "campaign_slug": {"bsonType": ["string", "null"]},
            "at": _date(),
            "active": _bool(),
            "expires_at": _date_or_null(),
        },
        required=("email_normalized", "reason", "at", "active"),
    ),
    indexes=(
        IndexSpec((("email_normalized", 1),), "ix_supp_email", unique=True),
        IndexSpec((("active", 1), ("reason", 1)), "ix_supp_active_reason"),
    ),
    enums={"reason": SUPPRESSION_REASONS},
)

CHANNELS = CollectionSpec(
    name="channels",
    validator=_jsonschema(
        {
            "channel_id": _str(),
            "campaign_id": _object_id_or_null(),
            "campaign_slug": _str(),
            "name": _str(),
            "platform": _enum(CHANNEL_PLATFORMS),
            "target_url": _str(),
            "tracked_link": _str(),
            "utm": _object(
                {"source": _str(), "medium": _str(), "content": _str()}, extra=True
            ),
            "copy": _object(
                {
                    "text": _str(),
                    "title": _str(),
                    "body": _str(),
                    "format": _str(),
                    "model": _str(),
                    "generated_at": _date_or_null(),
                    "source_file": _str(),
                },
                extra=True,
            ),
            "status": _enum(CHANNEL_STATUS),
            "priority": _int(minimum=1),
            "posted_at": _date_or_null(),
            "posted_by": _str(),
            "skip_reason": _str(),
            # PRD 47: the last browser run for this listing site.  The status
            # stays the human's field; these two point at the evidence.
            "last_run_at": _date_or_null(),
            "last_run_id": _str(),
            # PRD 48: where a community post landed, and why a room was
            # rejected or skipped.  A reason is data, not a failure.
            "posted_url": _str(),
            "outcome_reason": _str(),
            "metrics": _object(
                {"clicks": _int(), "signups": _int(), "as_of": _date_or_null()}, extra=True
            ),
            "notes": _array(_NOTE_ITEM),
        },
        required=("channel_id", "campaign_slug", "name", "platform", "status", "priority"),
    ),
    indexes=(
        IndexSpec((("channel_id", 1),), "ix_channel_id", unique=True),
        IndexSpec(
            (("campaign_slug", 1), ("status", 1), ("priority", 1)),
            "ix_channel_campaign_status_priority",
        ),
        IndexSpec((("platform", 1), ("status", 1)), "ix_channel_platform_status"),
    ),
    enums={
        "platform": CHANNEL_PLATFORMS,
        "status": CHANNEL_STATUS,
    },
)

FORMS = CollectionSpec(
    name="forms",
    validator=_jsonschema(
        {
            "company": _str(),
            "org_id": _object_id_or_null(),
            "url": _str(),
            "url_normalized": _str(),
            "status": _enum(FORM_STATUS),
            "attempts": _array(
                _object(
                    {
                        "at": _date_or_null(),
                        "status": _str(),
                        "error": _str(),
                        "form_url": _str(),
                    },
                    required=("status",),
                    extra=True,
                )
            ),
            "submitted_at": _date_or_null(),
            "agent": _str(),
        },
        required=("company", "url", "url_normalized", "status"),
    ),
    indexes=(
        IndexSpec((("url_normalized", 1),), "ix_form_url", unique=True),
        IndexSpec((("status", 1),), "ix_form_status"),
        IndexSpec((("org_id", 1),), "ix_form_org", sparse=True),
    ),
    enums={"status": FORM_STATUS},
)

GRANTS = CollectionSpec(
    name="grants",
    validator=_jsonschema(
        {
            "slug": _str(),
            "funder": _str(),
            "purpose": _str(),
            # ``amount`` is what was asked for (or, on a report, what has to be
            # accounted for).  ``null`` is honest: the seeded TEEEM obligations
            # name a due date, not a sum, so the month total omits them.
            "amount": {"bsonType": ["int", "double", "null"], "minimum": 0},
            "kind": _enum(GRANT_KINDS),
            # ``due_date`` is the calendar date this row is grouped by.
            "due_date": _date(),
            "status": _enum(GRANT_STATUS),
            "url": {"bsonType": ["string", "null"]},
            "required_fields": _array(_str()),
            "required_docs": _array(_str()),
            "application": _object(
                {
                    "sent_at": _date_or_null(),
                    "submitted_at": _date_or_null(),
                    "decision": _str(),
                    "awarded_amount": {
                        "bsonType": ["int", "double", "null"],
                        "minimum": 0,
                    },
                },
                extra=True,
            ),
            "report": _object(
                {
                    "period": _str(),
                    "due_date": _date_or_null(),
                    "submitted_at": _date_or_null(),
                },
                extra=True,
            ),
            "notes": _str(),
        },
        required=("slug", "funder", "kind", "due_date", "status"),
    ),
    indexes=(
        IndexSpec((("slug", 1),), "ix_grant_slug", unique=True),
        IndexSpec((("due_date", 1),), "ix_grant_due"),
        IndexSpec((("status", 1),), "ix_grant_status"),
    ),
    enums={"kind": GRANT_KINDS, "status": GRANT_STATUS},
)

SPONSORSHIP_AGREEMENTS = CollectionSpec(
    name="sponsorship_agreements",
    validator=_jsonschema(
        {
            "org_id": {"bsonType": "objectId"},
            "tier": _str(),
            "amount": {"bsonType": ["int", "double", "null"], "minimum": 0},
            "signed_on": _date_or_null(),
            # Recorded, never reconciled: the books live elsewhere (PRD 51 §4).
            "invoice_status": _str(),
            "payment_status": _str(),
            "benefits": _array(_BENEFIT_ITEM),
        },
        required=("org_id", "tier", "benefits"),
    ),
    indexes=(
        IndexSpec((("org_id", 1),), "ix_sponsor_agreement_org", unique=True),
    ),
    enums={"benefits.key": BENEFIT_KEYS},
)

RUNS = CollectionSpec(
    name="runs",
    validator=_jsonschema(
        {
            "kind": _enum(RUN_KINDS),
            "status": _enum(RUN_STATUS),
            "started_at": _date(),
            "finished_at": _date_or_null(),
            "params": _object({}, extra=True),
            "counts": _object({}, extra=True),
            "error": {"bsonType": ["string", "null"]},
            "notes": {"bsonType": ["string", "null"]},
        },
        required=("kind", "status", "started_at"),
    ),
    indexes=(
        IndexSpec((("kind", 1), ("started_at", -1)), "ix_run_kind_started"),
        IndexSpec((("status", 1),), "ix_run_status"),
    ),
    enums={"kind": RUN_KINDS, "status": RUN_STATUS},
)

SETTINGS = CollectionSpec(
    name="settings",
    validator={
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["_id", "value", "updated_at", "schema_version"],
            "properties": {
                "_id": _str(),
                "value": {},
                "created_at": _date(),
                "updated_at": _date(),
                "schema_version": _int(minimum=1),
            },
            # settings is a free-form singleton store; no legacy provenance.
            "additionalProperties": True,
        }
    },
    indexes=(),
    enums={},
)

COLLECTIONS: dict[str, CollectionSpec] = {
    spec.name: spec
    for spec in (
        CAMPAIGNS,
        ORGANIZATIONS,
        PEOPLE,
        OUTREACH,
        SUPPRESSIONS,
        CHANNELS,
        FORMS,
        GRANTS,
        SPONSORSHIP_AGREEMENTS,
        RUNS,
        SETTINGS,
    )
}


# ---------------------------------------------------------------------------
# apply / check / drop
# ---------------------------------------------------------------------------


def _canonical(value: Any) -> Any:
    """Make list-valued schema keywords order-insensitive for comparison."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("required", "enum") and isinstance(item, list):
                out[key] = sorted(item, key=str)
            elif key in ("bsonType", "type") and isinstance(item, list):
                out[key] = sorted(item, key=str)
            else:
                out[key] = _canonical(item)
        return out
    if isinstance(value, list):
        return [_canonical(item) for item in value]
    return value


def _collection_options(db: Database, name: str) -> dict[str, Any]:
    try:
        result = db.command("listCollections", filter={"name": name})
        batch = result.get("cursor", {}).get("firstBatch", [])
    except OperationFailure:
        return {}
    return batch[0].get("options", {}) if batch else {}


def _options_match(options: Mapping[str, Any], validator: dict[str, Any], level: str, action: str) -> bool:
    return (
        _canonical(options.get("validator", {})) == _canonical(validator)
        and options.get("validationLevel", "strict") == level
        and options.get("validationAction", "error") == action
    )


def apply(
    db: Database, *, validators: bool = True, strict: bool = False
) -> ApplyReport:
    """Create missing collections and reconcile validators/indexes.

    Idempotent: a second call with no changes returns empty ``created`` /
    ``updated`` / ``indexes`` lists.  DDL failures are collected in
    ``problems`` instead of aborting the run where possible.
    """
    report = ApplyReport()
    existing = set(db.list_collection_names())
    level = "strict" if strict else "moderate"
    action = "error" if strict else "warn"

    for name, spec in COLLECTIONS.items():
        is_new = name not in existing
        if is_new:
            try:
                db.create_collection(name)
                report.created.append(name)
            except CollectionInvalid:
                # Raced with another process; treat as existing.
                is_new = False
            except OperationFailure as exc:
                report.problems.append(f"{name}: create failed: {exc}")
                continue

        if validators:
            options = _collection_options(db, name)
            if not _options_match(options, spec.validator, level, action):
                try:
                    db.command(
                        "collMod",
                        name,
                        validator=spec.validator,
                        validationLevel=level,
                        validationAction=action,
                    )
                    if not is_new:
                        report.updated.append(name)
                except OperationFailure as exc:
                    if exc.code == 13:
                        report.problems.append(
                            f"{name}: collMod unauthorized (code 13); grant dbAdmin on "
                            f"{db.name} or run with --no-validators: {exc}"
                        )
                    else:
                        report.problems.append(f"{name}: collMod failed: {exc}")

        try:
            present = db[name].index_information()
        except OperationFailure as exc:
            report.problems.append(f"{name}: cannot read indexes: {exc}")
            continue
        for index in spec.indexes:
            current = present.get(index.name)
            if current is not None:
                keys_ok = [tuple(pair) for pair in current.get("key", [])] == list(index.keys)
                unique_ok = bool(current.get("unique", False)) == index.unique
                if keys_ok and unique_ok:
                    continue
                report.problems.append(
                    f"{name}.{index.name}: index exists with a different definition"
                )
                continue
            kwargs: dict[str, Any] = {
                "unique": index.unique,
                "name": index.name,
                "sparse": index.sparse,
            }
            if index.partial:
                kwargs["partialFilterExpression"] = dict(index.partial)
            try:
                db[name].create_index(list(index.keys), **kwargs)
                report.indexes.append(f"{name}.{index.name}")
            except OperationFailure as exc:
                report.problems.append(f"{name}.{index.name}: create_index failed: {exc}")
    return report


def check(db: Database) -> CheckReport:
    """Verify every collection, validator and index matches this module."""
    report: CheckReport = CheckReport(ok=True, collections={}, problems=[])
    existing = set(db.list_collection_names())
    for name, spec in COLLECTIONS.items():
        info: dict[str, Any] = {
            "count": 0,
            "indexes_ok": False,
            "validator_ok": False,
            "validation_action": None,
        }
        if name not in existing:
            report.problems.append(f"{name}: collection missing")
            report.collections[name] = info
            continue
        try:
            info["count"] = db[name].count_documents({})
            present = db[name].index_information()
        except OperationFailure as exc:
            report.problems.append(f"{name}: {exc}")
            report.collections[name] = info
            continue

        missing_indexes = [
            index.name
            for index in spec.indexes
            if index.name not in present
            or [tuple(pair) for pair in present[index.name].get("key", [])] != list(index.keys)
        ]
        info["indexes_ok"] = not missing_indexes
        if missing_indexes:
            report.problems.append(f"{name}: missing/mismatched indexes: {', '.join(missing_indexes)}")

        options = _collection_options(db, name)
        info["validation_action"] = options.get("validationAction")
        info["validator_ok"] = _canonical(options.get("validator", {})) == _canonical(
            spec.validator
        )
        if not info["validator_ok"]:
            report.problems.append(f"{name}: validator differs from schema.py")

        report.collections[name] = info

    report.ok = not report.problems
    return report


def drop_all(db: Database, *, confirm: Optional[str] = None) -> list[str]:
    """Drop every collection in the configured database.

    Refuses unless the database name ends in ``_test`` or *confirm* equals
    ``DROP-<dbname>``.  Returns the dropped collection names.
    """
    allowed = db.name.endswith("_test") or confirm == f"DROP-{db.name}"
    if not allowed:
        raise PermissionError(
            f"refusing to drop database {db.name!r}: use a *_test database or "
            f"pass confirm='DROP-{db.name}'"
        )
    names = db.list_collection_names()
    db.client.drop_database(db.name)
    return names


def counts(db: Database) -> dict[str, int]:
    """Document counts for the eleven collections (missing collections count 0)."""
    result: dict[str, int] = {}
    existing = set(db.list_collection_names())
    for name in COLLECTIONS:
        result[name] = db[name].count_documents({}) if name in existing else 0
    return result


def iter_specs() -> Iterable[CollectionSpec]:
    return COLLECTIONS.values()
