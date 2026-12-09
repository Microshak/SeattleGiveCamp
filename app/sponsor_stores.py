"""The sponsors screen's view models and store (PRD 51).

The decisions the screen makes live here as pure functions, so the route, the
templates and the offline tests all use the same rules:

* the board has the six columns from ``SPONSOR_STAGES``; the imported
  ``declined`` rows get their own final column instead of disappearing;
* a tier's amount is read from ``facts.yaml`` — never typed into a template;
* a benefit is owed until ``delivered_at`` is set; the roll-up counts promises
  from agreements whose sponsor has signed (or that carry a signing date);
* a sponsor with no agreement can still be moved through the pipeline, but the
  checklist is disabled and says why;
* the CSV is the shirt printer's list: signed sponsors, tier, the facts amount
  and whether the logo benefit is ticked with evidence.

``SponsorStore`` is the only part that talks to Mongo; the route tests replace
it with an in-memory fake.  ``last_owed``/``remember_owed`` hold the last count
this process computed, which is what the sidebar badge shows between board
loads.  Every sponsor write redirects back to the board, so the cached number is
refreshed by the action that changed it.
"""

from __future__ import annotations

import csv as csv_lib
import io
from collections import OrderedDict
from datetime import date, datetime, timezone
from typing import Any, Iterable, Mapping, Optional

from sgc.repo import sponsors as sponsors_repo

#: The sidebar badge's value: the last board load in this process, or ``None``
#: before one has happened (a fresh process never shows an invented number).
_LAST_OWED: Optional[int] = None

#: Chip tone for each stage, imported here so the template only sees a string.
STAGE_ORDER = sponsors_repo.STAGE_ORDER


def last_owed() -> Optional[int]:
    return _LAST_OWED


def remember_owed(value: int) -> int:
    global _LAST_OWED
    _LAST_OWED = int(value)
    return _LAST_OWED


def reset_owed() -> None:
    """Forget the cached badge count (tests and a fresh process)."""
    global _LAST_OWED
    _LAST_OWED = None


# ---------------------------------------------------------------------------
# Small renderers
# ---------------------------------------------------------------------------


def money(amount: Any) -> str:
    """``$5,000`` for a stored amount, ``""`` when it is not recorded."""
    if amount in (None, ""):
        return ""
    try:
        return f"${int(amount):,}"
    except (TypeError, ValueError):
        return ""


def compact_money(amount: Any) -> str:
    """``$5k`` / ``$2.5k`` for a board card, the mockup's shape."""
    if amount in (None, ""):
        return ""
    try:
        number = int(amount)
    except (TypeError, ValueError):
        return ""
    if number % 1000 == 0:
        return f"${number // 1000}k"
    return f"${number / 1000:g}k"


def _tier_value(tier: Any, field: str) -> Any:
    if isinstance(tier, Mapping):
        return tier.get(field)
    return getattr(tier, field, None)


def tier_amount(tiers: Iterable[Any], tier: Any) -> Optional[int]:
    """The facts amount for *tier*, matched case-insensitively; ``None`` if absent."""
    wanted = str(tier or "").strip().lower()
    if not wanted:
        return None
    for entry in tiers:
        name = str(_tier_value(entry, "name") or "").strip()
        if name.lower() != wanted:
            continue
        amount = _tier_value(entry, "amount")
        try:
            return int(amount) if amount is not None else None
        except (TypeError, ValueError):
            return None
    return None


def tier_name(tiers: Iterable[Any], tier: Any) -> str:
    """The facts spelling of *tier* when it exists, else the stored spelling."""
    wanted = str(tier or "").strip().lower()
    for entry in tiers:
        name = str(_tier_value(entry, "name") or "").strip()
        if name.lower() == wanted:
            return name
    return str(tier or "").strip()


def amount_for(agreement: Mapping[str, Any], tiers: Iterable[Any]) -> Optional[int]:
    """The tier's facts amount, falling back to the agreement's own amount."""
    facts_amount = tier_amount(tiers, agreement.get("tier"))
    if facts_amount is not None:
        return facts_amount
    try:
        stored = agreement.get("amount")
        return int(stored) if stored is not None else None
    except (TypeError, ValueError):
        return None


def _date_label(value: Any) -> str:
    if isinstance(value, datetime):
        return f"{value.day} {value.strftime('%b %Y')}"
    if isinstance(value, date):
        return f"{value.day} {value.strftime('%b %Y')}"
    return ""


def human_status(value: Any) -> str:
    """``not_sent`` -> ``not sent``; empty stays empty."""
    text = str(value or "").strip()
    return text.replace("_", " ") if text else ""


def _stage_map(sponsors: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    return {
        str(org.get("_id")): sponsors_repo.stage_of(org)
        for org in sponsors
        if org.get("_id") is not None
    }


# ---------------------------------------------------------------------------
# Organization display
# ---------------------------------------------------------------------------


def sponsor_domain(org: Mapping[str, Any]) -> str:
    domain = str(org.get("domain_normalized") or "").strip()
    if domain:
        return domain
    website = str(org.get("website") or "").strip()
    if website:
        return website.replace("https://", "").replace("http://", "").rstrip("/")
    for item in org.get("emails") or []:
        if item.get("address"):
            return str(item["address"])
    return ""


def sponsor_city(org: Mapping[str, Any]) -> str:
    address = org.get("address") or {}
    city = str(address.get("city") or "").strip()
    state = str(address.get("state") or "").strip()
    return ", ".join(part for part in (city, state) if part)


def sponsor_subtitle(org: Mapping[str, Any]) -> str:
    """The contact line under a name: person and title, else the reachable facts."""
    contact = org.get("contact") or {}
    name = str(contact.get("name") or "").strip()
    title = str(contact.get("title") or "").strip()
    if name:
        return " · ".join(part for part in (name, title) if part)
    return sponsor_domain(org) or sponsor_city(org)


def sponsor_meta(org: Mapping[str, Any]) -> str:
    """The card's second line, from data only — no invented relationship label."""
    contact = org.get("contact") or {}
    contact_name = str(contact.get("name") or "").strip()
    domain = sponsor_domain(org)
    if contact_name:
        return contact_name
    if domain:
        return domain
    return sponsor_city(org)


def sponsor_initial(org: Mapping[str, Any]) -> str:
    name = str(org.get("name") or "").strip()
    return (name[:1] or "·").upper()


# ---------------------------------------------------------------------------
# Agreements and benefits
# ---------------------------------------------------------------------------


def benefit_view(benefit: Mapping[str, Any]) -> dict[str, Any]:
    """One checklist row: label, promised-by, ticked state, evidence and date."""
    key = str(benefit.get("key") or "")
    delivered_at = benefit.get("delivered_at")
    delivered = delivered_at is not None
    evidence = str(benefit.get("evidence") or "").strip()
    label = str(benefit.get("label") or "").strip() or sponsors_repo.BENEFIT_LABELS.get(
        key, key.replace("_", " ").title()
    )
    detail = str(benefit.get("promised_by") or "").strip()
    if delivered:
        stamp = _date_label(delivered_at)
        detail = " · ".join(part for part in (f"Delivered {stamp}".strip(), evidence) if part)
    return {
        "key": key,
        "label": label,
        "promised_by": str(benefit.get("promised_by") or ""),
        "delivered": delivered,
        "delivered_at": delivered_at,
        "delivered_label": _date_label(delivered_at) if delivered else "",
        "evidence": evidence,
        "detail": detail,
        "css": "done" if delivered else "",
    }


def benefits_view(agreement: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The checklist in the PRD's key order, whatever order the row stored."""
    order = {key: index for index, key in enumerate(sponsors_repo.BENEFIT_KEYS)}
    benefits = sorted(
        (benefit for benefit in agreement.get("benefits") or []),
        key=lambda benefit: order.get(str(benefit.get("key") or ""), 99),
    )
    return [benefit_view(benefit) for benefit in benefits]


def agreement_view(
    agreement: Optional[Mapping[str, Any]], tiers: Iterable[Any]
) -> Optional[dict[str, Any]]:
    """The pane's agreement: tier and facts amount, recorded amount and checklist."""
    if not agreement:
        return None
    tier = tier_name(tiers, agreement.get("tier"))
    facts_amount = tier_amount(tiers, agreement.get("tier"))
    try:
        recorded = agreement.get("amount")
        recorded_amount = int(recorded) if recorded is not None else None
    except (TypeError, ValueError):
        recorded_amount = None
    benefits = benefits_view(agreement)
    owed = sum(1 for benefit in benefits if not benefit["delivered"])
    return {
        "id": str(agreement.get("_id") or ""),
        "org_id": str(agreement.get("org_id") or ""),
        "tier": tier,
        "tier_amount": facts_amount,
        "amount": recorded_amount,
        "amount_label": money(facts_amount if facts_amount is not None else recorded_amount),
        "tier_amount_label": money(facts_amount),
        "recorded_label": money(recorded_amount),
        "show_recorded": (
            recorded_amount is not None
            and (facts_amount is None or recorded_amount != facts_amount)
        ),
        "tier_in_facts": facts_amount is not None,
        "signed_on": agreement.get("signed_on"),
        "signed_label": _date_label(agreement.get("signed_on")),
        "invoice_status": human_status(agreement.get("invoice_status")),
        "payment_status": human_status(agreement.get("payment_status")),
        "benefits": benefits,
        "benefit_count": len(benefits),
        "delivered_count": sum(1 for benefit in benefits if benefit["delivered"]),
        "owed": owed,
    }


def is_signed(agreement: Mapping[str, Any], stage: str) -> bool:
    return sponsors_repo.is_signed(agreement, stage)


# ---------------------------------------------------------------------------
# Sponsors and the board
# ---------------------------------------------------------------------------


def sponsor_card(
    org: Mapping[str, Any],
    agreement: Optional[Mapping[str, Any]],
    tiers: Iterable[Any],
    *,
    selected: bool = False,
) -> dict[str, Any]:
    """One board card.  Tags come from the agreement, never from a target guess."""
    stage = sponsors_repo.stage_of(org)
    amount = amount_for(agreement, tiers) if agreement else None
    tags: list[dict[str, str]] = []
    if agreement:
        if amount is not None:
            tags.append({"label": compact_money(amount), "tone": "money", "title": "tier amount"})
        else:
            tags.append(
                {
                    "label": str(agreement.get("tier") or ""),
                    "tone": "",
                    "title": "tier recorded on the agreement",
                }
            )
        owed = sum(
            1
            for benefit in agreement.get("benefits") or []
            if benefit.get("delivered_at") is None
        )
        if owed and is_signed(agreement, stage):
            tags.append({"label": f"{owed} owed", "tone": "warn", "title": "benefits owed"})
        elif is_signed(agreement, stage):
            tags.append({"label": "benefits ✓", "tone": "", "title": "every benefit delivered"})
    elif sponsors_repo.signed_stage(stage):
        tags.append({"label": "no agreement", "tone": "warn", "title": "signed, but no agreement recorded"})
    return {
        "id": str(org.get("_id") or ""),
        "name": str(org.get("name") or ""),
        "initial": sponsor_initial(org),
        "meta": sponsor_meta(org),
        "subtitle": sponsor_subtitle(org),
        "stage": stage,
        "stage_label": sponsors_repo.stage_label(stage),
        "stage_tone": sponsors_repo.stage_tone(stage),
        "tags": tags,
        "selected": selected,
        "has_agreement": agreement is not None,
    }


def build_board(
    sponsors: Iterable[Mapping[str, Any]],
    agreements_by_org_id: Mapping[str, Mapping[str, Any]],
    tiers: Iterable[Any],
    *,
    selected_id: str = "",
) -> list[dict[str, Any]]:
    """Every sponsor, grouped by stage, with the six fixed columns plus any extras."""
    orgs = list(sponsors)
    columns: "OrderedDict[str, dict[str, Any]]" = OrderedDict()
    for stage in STAGE_ORDER:
        columns[stage] = _column(stage)
    ordered = sorted(
        orgs,
        key=lambda org: (str(org.get("name") or "").lower(), str(org.get("_id") or "")),
    )
    for org in ordered:
        stage = sponsors_repo.stage_of(org)
        if stage not in columns:
            columns[stage] = _column(stage)
        agreement = agreements_by_org_id.get(str(org.get("_id")))
        columns[stage]["sponsors"].append(
            sponsor_card(
                org,
                agreement,
                tiers,
                selected=str(org.get("_id")) == selected_id,
            )
        )
    board: list[dict[str, Any]] = []
    for stage, column in columns.items():
        count = len(column["sponsors"])
        board.append(
            {
                **column,
                "count": count,
                "count_label": str(count),
                "aria": f"{sponsors_repo.stage_label(stage)}: {count}",
            }
        )
    return board


def _column(stage: str) -> dict[str, Any]:
    return {
        "stage": stage,
        "label": sponsors_repo.stage_label(stage),
        "color": sponsors_repo.stage_color(stage),
        "tone": sponsors_repo.stage_tone(stage),
        "sponsors": [],
    }


def default_sponsor(
    sponsors: Iterable[Mapping[str, Any]],
    agreements_by_org_id: Mapping[str, Mapping[str, Any]],
) -> Optional[dict[str, Any]]:
    """Pick the sponsor the pane opens on: an owed one, else a signed one, else the first."""
    orgs = list(sponsors)
    if not orgs:
        return None

    def owed(org: Mapping[str, Any]) -> bool:
        agreement = agreements_by_org_id.get(str(org.get("_id")))
        if not agreement:
            return False
        stage = sponsors_repo.stage_of(org)
        return is_signed(agreement, stage) and bool(sponsors_repo.owed_benefits(agreement))

    for org in orgs:
        if owed(org):
            return org
    for org in orgs:
        if sponsors_repo.signed_stage(sponsors_repo.stage_of(org)):
            return org
    return orgs[0]


def selected_sponsor(
    org: Optional[Mapping[str, Any]],
    agreement: Optional[Mapping[str, Any]],
    tiers: Iterable[Any],
) -> Optional[dict[str, Any]]:
    """The right pane: the sponsor, its stage moves and its agreement/checklist."""
    if org is None:
        return None
    stage = sponsors_repo.stage_of(org)
    card = sponsor_card(org, agreement, tiers, selected=True)
    moves = [
        {"stage": next_stage, "label": sponsors_repo.stage_label(next_stage)}
        for next_stage in sponsors_repo.next_stages(stage)
    ]
    pipeline = org.get("pipeline") or {}
    return {
        **card,
        "agreement": agreement_view(agreement, tiers),
        "legal_next": moves,
        "can_move": bool(moves),
        "owner": str(pipeline.get("owner") or ""),
        "next_action_at": pipeline.get("next_action_at"),
    }


# ---------------------------------------------------------------------------
# Stats and CSV
# ---------------------------------------------------------------------------


def summarize(
    sponsors: Iterable[Mapping[str, Any]],
    agreements: Iterable[Mapping[str, Any]],
    tiers: Iterable[Any],
    owed: Mapping[str, Any],
) -> dict[str, Any]:
    """The four stat cards: committed, collected, benefits owed, prospects."""
    orgs = list(sponsors)
    stages = _stage_map(orgs)
    signed_agreements = [
        agreement
        for agreement in agreements
        if stages.get(str(agreement.get("org_id") or "")) in sponsors_repo.SIGNED_STAGES
        or (
            agreement.get("signed_on") is not None
            and str(agreement.get("org_id") or "") in stages
        )
    ]
    pledged = sum(
        amount_for(agreement, tiers) or 0 for agreement in signed_agreements
    )
    collected = sum(
        amount_for(agreement, tiers) or 0
        for agreement in signed_agreements
        if stages.get(str(agreement.get("org_id") or ""))
        in ("paid", "fulfilled")
    )
    committed = sum(
        1 for org in orgs if sponsors_repo.signed_stage(sponsors_repo.stage_of(org))
    )
    prospects = sum(
        1 for org in orgs if sponsors_repo.stage_of(org) == "prospect"
    )
    outstanding = max(0, pledged - collected)
    owed_benefits = int(owed.get("benefits") or 0)
    logo_missing = any(
        benefit.get("key") == "logo_shirt" and benefit.get("delivered_at") is None
        for agreement in signed_agreements
        for benefit in agreement.get("benefits") or []
    )
    if not pledged:
        committed_detail = "no amounts recorded yet"
    else:
        committed_detail = f"{money(pledged)} pledged"
    if not pledged:
        collected_detail = "no agreements yet"
    elif outstanding:
        collected_detail = f"{money(outstanding)} outstanding"
    else:
        collected_detail = "nothing outstanding"
    if not owed_benefits:
        owed_detail = "every promise delivered"
    elif logo_missing:
        owed_detail = "logo still missing"
    else:
        owed_detail = f"across {int(owed.get('sponsors') or 0)} sponsor(s)"
    return {
        "total": len(orgs),
        "committed": committed,
        "committed_detail": committed_detail,
        "pledged": pledged,
        "collected": collected,
        "collected_label": money(collected),
        "outstanding": outstanding,
        "collected_detail": collected_detail,
        "owed": owed_benefits,
        "owed_detail": owed_detail,
        "logo_missing": logo_missing,
        "prospects": len(orgs),
        "prospect_detail": (
            f"{prospects} never contacted"
            if prospects
            else "every prospect has been contacted"
        ),
    }


def csv_rows(
    sponsors: Iterable[Mapping[str, Any]],
    agreements: Iterable[Mapping[str, Any]],
    tiers: Iterable[Any],
) -> list[list[str]]:
    """The shirt printer's rows: signed sponsors, tier, amount and logo on file."""
    orgs = {
        str(org.get("_id")): org
        for org in sponsors
        if org.get("_id") is not None
    }
    rows: list[tuple[str, list[str]]] = []
    for agreement in agreements:
        org_id = str(agreement.get("org_id") or "")
        org = orgs.get(org_id)
        if org is None:
            continue
        stage = sponsors_repo.stage_of(org)
        if stage not in sponsors_repo.SIGNED_STAGES:
            continue
        amount = amount_for(agreement, tiers)
        rows.append(
            (
                str(org.get("name") or "").lower(),
                [
                    str(org.get("name") or ""),
                    tier_name(tiers, agreement.get("tier")),
                    str(amount) if amount is not None else "",
                    "y" if sponsors_repo.logo_on_file(agreement) else "n",
                ],
            )
        )
    rows.sort(key=lambda row: row[0])
    return [row for _, row in rows]


def csv_text(
    sponsors: Iterable[Mapping[str, Any]],
    agreements: Iterable[Mapping[str, Any]],
    tiers: Iterable[Any],
) -> str:
    """The whole CSV in one string, header included."""
    buffer = io.StringIO(newline="")
    writer = csv_lib.writer(buffer)
    writer.writerow(("name", "tier", "amount", "logo_on_file"))
    writer.writerows(csv_rows(sponsors, agreements, tiers))
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# The Mongo-backed store
# ---------------------------------------------------------------------------


class SponsorStore:
    """The sponsors screen's read/write path over the committed repository."""

    def sponsors(self) -> list[dict[str, Any]]:
        return sponsors_repo.list_sponsors()

    def agreements(self) -> list[dict[str, Any]]:
        return sponsors_repo.list_agreements()

    def agreement_for(self, org_id: str) -> Optional[dict[str, Any]]:
        return sponsors_repo.agreement_for(org_id)

    def agreement(self, agreement_id: str) -> Optional[dict[str, Any]]:
        return sponsors_repo.get_agreement(agreement_id)

    def set_stage(self, org_id: str, stage: str) -> dict[str, Any]:
        return sponsors_repo.set_stage(org_id, stage)

    def mark_benefit(
        self, agreement_id: str, key: str, evidence: str
    ) -> dict[str, Any]:
        return sponsors_repo.mark_benefit(agreement_id, key, evidence)

    def undo_benefit(self, agreement_id: str, key: str) -> dict[str, Any]:
        return sponsors_repo.undo_benefit(agreement_id, key)


def get_sponsor_store() -> SponsorStore:
    """FastAPI dependency; the route tests override this with a fake."""
    return SponsorStore()


def when(value: Any) -> str:
    """A local timestamp for the run/evidence hints (empty when absent)."""
    if not isinstance(value, (datetime, date)):
        return ""
    moment = value
    if isinstance(value, datetime):
        if value.tzinfo is None:
            moment = value.replace(tzinfo=timezone.utc)
        moment = moment.astimezone()
    return moment.strftime("%d %b %Y %H:%M")
