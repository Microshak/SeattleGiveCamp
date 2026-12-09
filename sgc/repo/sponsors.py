"""Repository for the sponsor pipeline and its agreements (PRD 51).

Two collections are read here.  The sponsor itself is an ``organizations`` row
with ``kind: sponsor_prospect``; its stage lives in ``organizations.pipeline.
stage`` like every other kind.  What the sponsor was promised lives in
``sponsorship_agreements``: one row per sponsor (``org_id`` is unique) with the
tier, the recorded invoice/payment state and the benefit checklist.

The failure this module exists to prevent is a promised benefit that is never
delivered, so the read helpers (:func:`owed_summary`, :func:`logo_on_file`) are
pure functions over rows, and the writes are small and audited:

``set_stage``       one legal move in ``TRANSITIONS`` + one ``runs`` row;
``mark_benefit``    timestamp + evidence on one benefit + one ``runs`` row;
``undo_benefit``    clears both again + one ``runs`` row.

Amounts are **not** reconciled here.  The amount displayed for a tier comes from
``facts.yaml`` (see ``app.sponsor_stores.tier_amount``); this repository only
stores what the agreement row itself recorded.
"""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from typing import Any, Iterable, Mapping, Optional

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from sgc.db import get_db
from sgc.enums import BENEFIT_KEYS, SPONSOR_STAGES
from sgc.repo import organizations as orgs_repo
from sgc.repo import runs as runs_repo
from sgc.repo._util import as_object_id, envelope, utcnow

# ---------------------------------------------------------------------------
# The board's vocabulary
# ---------------------------------------------------------------------------

#: The six columns, in the order the PRD names them.
STAGE_ORDER: tuple[str, ...] = SPONSOR_STAGES

STAGE_LABELS: dict[str, str] = {
    "prospect": "Prospect",
    "contacted": "Contacted",
    "negotiating": "Negotiating",
    "signed": "Signed",
    "paid": "Paid",
    "fulfilled": "Fulfilled",
    # Not one of the six, but the imported rows already carry it and a sponsor
    # must not disappear from a board that claims to show every sponsor.
    "declined": "Declined",
}

#: Chip tones that already exist in ``console.css`` (``.chip.st-*``).
STAGE_TONES: dict[str, str] = {
    "prospect": "new",
    "contacted": "amber",
    "negotiating": "blue",
    "signed": "green",
    "paid": "teal",
    "fulfilled": "green",
    "declined": "red",
}

#: The little square in the board header, copied from the mockup.
STAGE_COLORS: dict[str, str] = {
    "prospect": "#cbd5e1",
    "contacted": "#f59e0b",
    "negotiating": "#1d4ed8",
    "signed": "#15803d",
    "paid": "#0e7490",
    "fulfilled": "#00d084",
    "declined": "#b91c1c",
}

#: A sponsor at one of these stages has signed; benefits are owed from here on.
SIGNED_STAGES: tuple[str, ...] = ("signed", "paid", "fulfilled")

#: The four stages the importer wrote before PRD 51.  They stay legal in the
#: validator and map onto the new board rather than disappearing from it.
LEGACY_STAGES: dict[str, str] = {
    "not_contacted": "prospect",
    "replied": "negotiating",
    "declined": "declined",
}

#: Forward-only by one step: the board is a fulfilment checklist, not a CRM.
TRANSITIONS: dict[str, tuple[str, ...]] = {
    "prospect": ("contacted",),
    "contacted": ("negotiating",),
    "negotiating": ("signed",),
    "signed": ("paid",),
    "paid": ("fulfilled",),
    "fulfilled": (),
    "declined": (),
}

BENEFIT_LABELS: dict[str, str] = {
    "logo_shirt": "Logo on the shirt",
    "logo_site": "Logo on the website",
    "social_post": "Social post",
    "booth": "Recruiting table / booth",
    "email_mention": "Mention in an email",
    "program_ad": "Program ad",
    "other": "Other",
}

#: The statuses a person may record on an agreement.  They are display-only:
#: nothing on this screen reconciles money (PRD 51 §4).
DEFAULT_INVOICE_STATUS = "not_sent"
DEFAULT_PAYMENT_STATUS = "unpaid"


class SponsorError(RuntimeError):
    """A sponsor write that cannot be made, with a code the route can show."""

    def __init__(
        self,
        code: str,
        message: str = "",
        *,
        legal_next: Iterable[str] = (),
        http_status: Optional[int] = None,
    ) -> None:
        self.code = code
        self.legal_next = tuple(legal_next)
        self.http_status = http_status or _STATUS_FOR.get(code, 400)
        super().__init__(message or code)


_STATUS_FOR: dict[str, int] = {
    "not_found": 404,
    "duplicate_agreement": 409,
    "invalid_transition": 409,
    "invalid_stage": 400,
    "invalid_benefit": 400,
    "unknown_benefit": 400,
    "evidence_required": 400,
    "invalid_amount": 400,
    "invalid_tier": 400,
    "invalid_org": 400,
}


def _coll():
    return get_db()["sponsorship_agreements"]


# ---------------------------------------------------------------------------
# Stage maths (pure: the offline tests import these)
# ---------------------------------------------------------------------------


def stage_of(org: Mapping[str, Any]) -> str:
    """The board stage for one organization row.

    A missing stage is a ``prospect`` (the importer never wrote one).  The four
    legacy values map onto the new board.  An unknown value is returned as-is so
    the board can show it in its own column instead of mislabelling the row.
    """
    pipeline = org.get("pipeline") or {}
    raw = str(pipeline.get("stage") or "").strip()
    if raw in SPONSOR_STAGES:
        return raw
    if raw in LEGACY_STAGES:
        return LEGACY_STAGES[raw]
    return raw or "prospect"


def stage_label(stage: str) -> str:
    return STAGE_LABELS.get(stage, stage.replace("_", " ").title() if stage else "")


def stage_tone(stage: str) -> str:
    return STAGE_TONES.get(stage, "new")


def stage_color(stage: str) -> str:
    return STAGE_COLORS.get(stage, "#cbd5e1")


def next_stages(stage: str) -> tuple[str, ...]:
    """The legal next stages from *stage* (empty for fulfilled/declined)."""
    return TRANSITIONS.get(stage, ())


def can_transition(current: str, new: str) -> bool:
    """True when one stage may follow another (the same stage is a no-op)."""
    return current == new or new in next_stages(current)


def signed_stage(stage: str) -> bool:
    """True once a sponsor has signed; benefits are owed from here on."""
    return stage in SIGNED_STAGES


def is_signed(agreement: Mapping[str, Any], stage: str) -> bool:
    """An agreement is signed if it has a signing date or its sponsor has signed.

    Two honest signals of the same fact: the date recorded on the agreement and
    the stage on the organization.  Either one means the promise is live, and a
    benefit from it must not be forgotten.
    """
    return agreement.get("signed_on") is not None or signed_stage(stage)


# ---------------------------------------------------------------------------
# Date/number coercion
# ---------------------------------------------------------------------------


def as_date(value: Any) -> Optional[date]:
    """A date, datetime or ``YYYY-MM-DD`` string as a :class:`date`."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return date.fromisoformat(value.strip()[:10])
        except ValueError:
            return None
    return None


def as_datetime(value: Any) -> Optional[datetime]:
    """Midnight UTC on *value*'s day, as the stored date field."""
    day = as_date(value)
    if day is None:
        return None
    return datetime.combine(day, time.min, tzinfo=timezone.utc)


def _text(value: Any) -> str:
    return str(value or "").strip()


def _whole_number(value: Any, field: str) -> Optional[int]:
    if value in (None, ""):
        return None
    try:
        number = int(str(value).replace(",", "").replace("$", "").strip())
    except (TypeError, ValueError):
        raise SponsorError(
            "invalid_amount", f"{field} must be a whole number"
        ) from None
    if number < 0:
        raise SponsorError("invalid_amount", f"{field} must not be negative")
    return number


def _benefit_item(raw: Any) -> dict[str, Any]:
    """Normalise one benefit: a key string, or a partial dict."""
    if isinstance(raw, str):
        key = raw.strip()
        item: Mapping[str, Any] = {}
    elif isinstance(raw, Mapping):
        item = raw
        key = str(item.get("key") or "").strip()
    else:
        raise SponsorError("invalid_benefit", "Each benefit must be a key or a mapping")
    if key not in BENEFIT_KEYS:
        raise SponsorError(
            "invalid_benefit",
            f"Unknown benefit key {key!r}; choose from {', '.join(BENEFIT_KEYS)}.",
        )
    delivered_at = as_datetime(item.get("delivered_at"))
    return {
        "key": key,
        "label": _text(item.get("label")) or BENEFIT_LABELS[key],
        "promised_by": _text(item.get("promised_by")),
        "delivered_at": delivered_at,
        "evidence": _text(item.get("evidence")),
    }


def normalize_benefits(benefits: Any) -> list[dict[str, Any]]:
    """Deduplicate benefits by key and order them by :data:`BENEFIT_KEYS`."""
    if benefits in (None, ""):
        return []
    if isinstance(benefits, (str, Mapping)):
        benefits = [benefits]
    by_key: dict[str, dict[str, Any]] = {}
    for raw in benefits:
        item = _benefit_item(raw)
        by_key.setdefault(item["key"], item)
    order = {key: index for index, key in enumerate(BENEFIT_KEYS)}
    return sorted(by_key.values(), key=lambda item: order.get(item["key"], 99))


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


def list_sponsors() -> list[dict[str, Any]]:
    """Every ``sponsor_prospect`` organization, by name."""
    return orgs_repo.find_orgs(kind="sponsor_prospect")


def get_sponsor(org_id: str | ObjectId) -> Optional[dict[str, Any]]:
    org = orgs_repo.get_org(org_id)
    return org if org is not None and org.get("kind") == "sponsor_prospect" else None


def list_agreements() -> list[dict[str, Any]]:
    """Every agreement, in insertion order (the board joins by ``org_id``)."""
    return list(_coll().find({}).sort([("_id", 1)]))


def get_agreement(agreement_id: str | ObjectId) -> Optional[dict[str, Any]]:
    oid = as_object_id(agreement_id)
    return _coll().find_one({"_id": oid}) if oid else None


def agreement_for(org_id: str | ObjectId) -> Optional[dict[str, Any]]:
    oid = as_object_id(org_id)
    return _coll().find_one({"org_id": oid}) if oid else None


def agreements_by_org() -> dict[str, dict[str, Any]]:
    """Agreements keyed by ``str(org_id)``, for the board join."""
    return {
        str(doc.get("org_id")): doc
        for doc in list_agreements()
        if doc.get("org_id") is not None
    }


def benefit_for(
    agreement: Mapping[str, Any], key: str
) -> Optional[dict[str, Any]]:
    """One stored benefit by key, or ``None``."""
    return next(
        (
            benefit
            for benefit in agreement.get("benefits") or []
            if str(benefit.get("key") or "") == key
        ),
        None,
    )


def owed_benefits(
    agreement: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """The promised benefits still waiting to be delivered."""
    return [
        benefit
        for benefit in agreement.get("benefits") or []
        if benefit.get("delivered_at") is None
    ]


def logo_on_file(
    agreement: Optional[Mapping[str, Any]],
) -> bool:
    """True when the shirt logo was promised, delivered and evidenced.

    The PRD's schema has no separate asset field, so the logo benefit's
    evidence *is* the logo on file: ``logo_shirt`` ticked with a URL or file
    name.  That is what the shirt printer's CSV reports.
    """
    if not agreement:
        return False
    benefit = benefit_for(agreement, "logo_shirt")
    return bool(
        benefit
        and benefit.get("delivered_at") is not None
        and _text(benefit.get("evidence"))
    )


# ---------------------------------------------------------------------------
# Writes
# ---------------------------------------------------------------------------


def create_agreement(row: Mapping[str, Any]) -> dict[str, Any]:
    """Insert one agreement for a sponsor; one agreement per sponsor.

    There is no create form in PRD 51's scope: the screen displays and fulfils
    an agreement, and this function is the write path the seed/tests/future PRD
    use.  ``DuplicateKeyError`` on ``org_id`` is a readable
    ``duplicate_agreement`` rather than a traceback.
    """
    oid = as_object_id(row.get("org_id"))
    if oid is None:
        raise SponsorError("invalid_org", "An agreement needs an organization id.")
    org = get_sponsor(oid)
    if org is None:
        raise SponsorError(
            "not_found", f"No sponsor_prospect organization has the id {oid}."
        )
    tier = _text(row.get("tier"))
    if not tier:
        raise SponsorError("invalid_tier", "An agreement needs a tier.")
    signed_on = as_datetime(row.get("signed_on"))
    doc: dict[str, Any] = {
        "org_id": oid,
        "tier": tier,
        "amount": _whole_number(row.get("amount"), "amount"),
        "signed_on": signed_on,
        "invoice_status": _text(row.get("invoice_status"))
        or DEFAULT_INVOICE_STATUS,
        "payment_status": _text(row.get("payment_status"))
        or DEFAULT_PAYMENT_STATUS,
        "benefits": normalize_benefits(row.get("benefits")),
        **envelope(),
    }
    try:
        inserted = _coll().insert_one(doc).inserted_id
    except DuplicateKeyError:
        raise SponsorError(
            "duplicate_agreement",
            f"{org.get('name') or oid} already has an agreement. Edit that one.",
        ) from None
    return get_agreement(inserted) or doc


def _audit(kind: str, params: dict[str, Any]) -> Optional[str]:
    """Write one ``runs`` row for an action that already happened."""
    run_id = runs_repo.start_run(kind, params)
    runs_repo.finish_run(run_id, "ok", counts={"actions": 1})
    return str(run_id)


def set_stage(org_id: str | ObjectId, stage: str) -> dict[str, Any]:
    """Move one sponsor one legal step; an illegal move raises with the legal set."""
    oid = as_object_id(org_id)
    if oid is None:
        raise SponsorError("not_found", f"No sponsor has the id {org_id}.")
    org = get_sponsor(oid)
    if org is None:
        raise SponsorError("not_found", f"No sponsor has the id {oid}.")
    current = stage_of(org)
    target = _text(stage)
    if target not in SPONSOR_STAGES:
        raise SponsorError(
            "invalid_stage",
            f"Unknown sponsor stage {target or '(empty)'!r}; "
            f"choose from {', '.join(SPONSOR_STAGES)}.",
            legal_next=next_stages(current),
        )
    legal = next_stages(current)
    if target == current:
        return {
            "org": org,
            "org_id": str(oid),
            "from_stage": current,
            "stage": target,
            "legal_next": list(legal),
            "run_id": None,
        }
    if target not in legal:
        allowed = ", ".join(legal) if legal else "none — this sponsor is finished"
        raise SponsorError(
            "invalid_transition",
            f"A sponsor cannot go from {stage_label(current)} to "
            f"{stage_label(target)}. Legal next stages: {allowed}.",
            legal_next=legal,
        )
    orgs_repo.set_pipeline(oid, stage=target)
    run_id = _audit(
        "sponsor.stage",
        {
            "org_id": str(oid),
            "org_name": str(org.get("name") or ""),
            "from": current,
            "to": target,
            "by": "console",
        },
    )
    updated = get_sponsor(oid) or org
    return {
        "org": updated,
        "org_id": str(oid),
        "from_stage": current,
        "stage": target,
        "legal_next": list(next_stages(target)),
        "run_id": run_id,
    }


def _benefit_agreement(agreement_id: str | ObjectId) -> tuple[ObjectId, dict[str, Any]]:
    oid = as_object_id(agreement_id)
    if oid is None:
        raise SponsorError("not_found", f"No agreement has the id {agreement_id}.")
    agreement = _coll().find_one({"_id": oid})
    if agreement is None:
        raise SponsorError("not_found", f"No agreement has the id {oid}.")
    return oid, agreement


def _require_benefit(agreement: Mapping[str, Any], key: str) -> None:
    if key not in BENEFIT_KEYS:
        raise SponsorError(
            "invalid_benefit",
            f"Unknown benefit key {key!r}; choose from {', '.join(BENEFIT_KEYS)}.",
        )
    if benefit_for(agreement, key) is None:
        raise SponsorError(
            "unknown_benefit",
            f"This agreement does not carry the {BENEFIT_LABELS.get(key, key)} benefit.",
        )


def mark_benefit(
    agreement_id: str | ObjectId,
    key: str,
    evidence: Any = "",
    *,
    at: Optional[datetime] = None,
) -> dict[str, Any]:
    """Tick one benefit: store the timestamp and the evidence text."""
    oid, agreement = _benefit_agreement(agreement_id)
    _require_benefit(agreement, key)
    text = _text(evidence)
    if not text:
        raise SponsorError(
            "evidence_required",
            "Marking a benefit delivered needs evidence: a URL or a file name.",
        )
    moment = at or utcnow()
    _coll().update_one(
        {"_id": oid, "benefits.key": key},
        {
            "$set": {
                "benefits.$.delivered_at": moment,
                "benefits.$.evidence": text,
                "updated_at": utcnow(),
            }
        },
    )
    org_id = str(agreement.get("org_id") or "")
    _audit(
        "sponsor.benefit",
        {
            "agreement_id": str(oid),
            "org_id": org_id,
            "key": key,
            "action": "delivered",
            "evidence": text,
            "by": "console",
        },
    )
    return get_agreement(oid) or agreement


def undo_benefit(agreement_id: str | ObjectId, key: str) -> dict[str, Any]:
    """Untick one benefit: the timestamp and evidence are cleared again."""
    oid, agreement = _benefit_agreement(agreement_id)
    _require_benefit(agreement, key)
    _coll().update_one(
        {"_id": oid, "benefits.key": key},
        {
            "$set": {
                "benefits.$.delivered_at": None,
                "benefits.$.evidence": "",
                "updated_at": utcnow(),
            }
        },
    )
    _audit(
        "sponsor.benefit",
        {
            "agreement_id": str(oid),
            "org_id": str(agreement.get("org_id") or ""),
            "key": key,
            "action": "undone",
            "by": "console",
        },
    )
    return get_agreement(oid) or agreement


# ---------------------------------------------------------------------------
# The roll-up
# ---------------------------------------------------------------------------


def owed_summary(
    sponsors: Iterable[Mapping[str, Any]],
    agreements: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    """Count undelivered benefits promised by signed agreements.

    Returns ``benefits`` (the number the nav badge and banner show) and
    ``sponsors`` (how many sponsors have at least one).  The per-org counts are
    included so the board can badge a card too.
    """
    stages = {
        str(org.get("_id")): stage_of(org)
        for org in sponsors
        if org.get("_id") is not None
    }
    total = 0
    by_org: dict[str, int] = {}
    for agreement in agreements:
        org_id = str(agreement.get("org_id") or "")
        stage = stages.get(org_id)
        if stage is None or not is_signed(agreement, stage):
            continue
        pending = len(owed_benefits(agreement))
        if not pending:
            continue
        by_org[org_id] = pending
        total += pending
    return {
        "benefits": total,
        "sponsors": len(by_org),
        "by_org": by_org,
    }
