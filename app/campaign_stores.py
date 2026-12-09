"""Mongo-backed store for the campaign screens (PRD 43).

The routes depend on :class:`CampaignStore`, so tests inject a fake with the
same method surface and never open a connection.  The four write methods are
thin wrappers over :mod:`sgc.repo.campaigns`: the repo owns the verbs and the
``runs`` audit row, the store owns the view model the templates render.

A campaign is one bound unit — list ⇄ template plus a pace.  The templates get
``list`` and ``template`` dicts that already answer "is anything bound?", so a
card never has to print an empty gap.
"""

from __future__ import annotations

from typing import Any, Optional

from sgc.repo import campaigns as campaigns_repo
from sgc.repo import organizations as orgs_repo
from sgc.repo import outreach
from sgc.repo import people as people_repo
from sgc.repo.campaigns import CampaignError

#: The kinds the Volunteers section is allowed to show.  A future Nonprofits or
#: Money campaign screen constructs the store with its own kind.
SECTION_KIND = "volunteer_recruitment"

#: Status → chip tone.  The statuses are sgc.enums.CAMPAIGN_STATUS.
STATE_TONES = {
    "draft": "new",
    "active": "blue",
    "paused": "amber",
    "done": "green",
    "archived": "new",
}

#: Ledger states that count as a delivered send for the progress bar.
SENT_STATUSES = ("sent", "delivered", "replied")


def _text(value: Any) -> str:
    return str(value or "").strip()


def _int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def interval_label(delivery: Optional[dict[str, Any]]) -> str:
    """``every 10 min`` / ``every 90 s`` / ``no pace set`` for one campaign."""
    seconds = _int((delivery or {}).get("interval_seconds"))
    if seconds <= 0:
        return "no pace set"
    if seconds % 60 == 0:
        return f"every {seconds // 60} min"
    return f"every {seconds} s"


def window_label(delivery: Optional[dict[str, Any]]) -> str:
    """``08:00–20:00`` when both ends are set, else an honest empty string."""
    delivery = delivery or {}
    start = _text(delivery.get("window_start"))
    end = _text(delivery.get("window_end"))
    if start and end:
        return f"{start}–{end}"
    return ""


def start_label(delivery: Optional[dict[str, Any]]) -> str:
    """The stored start date as ``12 Jan`` plus its year, or ``not scheduled``."""
    value = (delivery or {}).get("start_at")
    if value in (None, ""):
        return "not scheduled"
    try:
        return value.strftime("%d %b %Y")
    except AttributeError:
        return str(value)


def audience_size(row: dict[str, Any]) -> int:
    """The people or organizations the campaign's audience rules select."""
    audience = row.get("audience") or {}
    people = sum(
        people_repo.count_people(role=role)
        for role in audience.get("roles") or []
        if role
    )
    orgs = sum(
        orgs_repo.count_orgs(kind=kind)
        for kind in audience.get("kinds") or []
        if kind
    )
    return people + orgs


class CampaignStore:
    """Read and write path for one section's campaigns."""

    def __init__(self, kind: str = SECTION_KIND) -> None:
        self.kind = kind

    # -- view models ------------------------------------------------------

    def _card(self, row: dict[str, Any]) -> dict[str, Any]:
        slug = _text(row.get("slug"))
        status = _text(row.get("status")) or "draft"
        delivery = row.get("delivery") or {}
        list_id = _text(row.get("list_id"))
        template_id = _text(row.get("template_id"))
        people = audience_size(row)
        counts = outreach.counts_for_campaigns([slug])
        sent = sum(counts.get(state, 0) for state in SENT_STATUSES)
        queued = counts.get("queued", 0)
        percent = min(100, round(sent * 100 / people)) if people else 0
        return {
            "slug": slug,
            "name": _text(row.get("name")) or slug,
            "kind": _text(row.get("kind")),
            "status": status,
            "state_label": status,
            "state_tone": STATE_TONES.get(status, "new"),
            "year": row.get("year"),
            "list": {
                "id": list_id,
                "name": _text(row.get("list_name")) or list_id,
                "people": people,
                "has": bool(list_id),
            },
            "template": {
                "id": template_id,
                "name": _text(row.get("template_name")) or template_id,
                "recipients": people,
                "has": bool(template_id),
            },
            "sends": sum(counts.values()),
            "sent": sent,
            "queued": queued,
            "percent": percent,
            "interval_label": interval_label(delivery),
            "window_label": window_label(delivery),
        }

    def list(self, kind: Optional[str] = None) -> list[dict[str, Any]]:
        rows = campaigns_repo.list_campaigns(kind=kind or self.kind)
        return [self._card(row) for row in rows]

    def stats(self, rows: list[dict[str, Any]]) -> dict[str, int]:
        return {
            "campaigns": len(rows),
            "queued": sum(row["queued"] for row in rows),
            "sent": sum(row["sent"] for row in rows),
        }

    def get(self, slug: str) -> dict[str, Any]:
        row = campaigns_repo.get_campaign(slug)
        if row is None:
            raise CampaignError("not_found", f"No campaign has the slug {slug!r}.")
        card = self._card(row)
        delivery = row.get("delivery") or {}
        card["delivery"] = delivery
        card["start_label"] = start_label(delivery)
        card["audience"] = row.get("audience") or {}
        card["email_defaults"] = row.get("email_defaults") or {}
        card["goal_amount"] = row.get("goal_amount")
        card["sender"] = row.get("sender") or {}
        return card

    def references(self, slug: str) -> dict[str, Any]:
        return campaigns_repo.campaign_references(slug)

    # -- verbs ------------------------------------------------------------

    def create(self, doc: dict[str, Any]) -> dict[str, Any]:
        return campaigns_repo.create_campaign(doc)

    def rename(self, slug: str, name: str) -> dict[str, Any]:
        return campaigns_repo.rename_campaign(slug, name)

    def duplicate(self, slug: str) -> str:
        return campaigns_repo.duplicate_campaign(slug)

    def delete(self, slug: str, *, confirm: bool = False) -> dict[str, Any]:
        return campaigns_repo.delete_campaign(slug, confirm=confirm)


def get_campaign_store() -> CampaignStore:
    return CampaignStore()


__all__ = [
    "CampaignError",
    "CampaignStore",
    "SECTION_KIND",
    "audience_size",
    "get_campaign_store",
    "interval_label",
    "window_label",
]
