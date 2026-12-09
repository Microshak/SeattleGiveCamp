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

import re
from typing import Any, Iterable, Optional

from sgc import audience as audience_lib
from sgc import pipeline
from sgc import template_checks
from sgc import templates_store
from sgc.repo import campaigns as campaigns_repo
from sgc.repo import organizations as orgs_repo
from sgc.repo import outreach
from sgc.repo import people as people_repo
from sgc.repo import runs as runs_repo
from sgc.repo import suppressions as suppressions_repo
from sgc.repo.campaigns import CampaignError

from app.rosters import FieldError, clean_field
from app.roster_stores import OrganizationsStore, PeopleStore

#: The kinds the Volunteers section is allowed to show.  A future Nonprofits or
#: Money campaign screen constructs the store with its own kind.
SECTION_KIND = "volunteer_recruitment"

#: The two member kinds a campaign's materialised list may reference.
MEMBER_KINDS = ("person", "org")

#: The fields the audience table lets a person edit in place.  The domain column
#: (First year / City) is display-only, exactly like the mockup.
AUDIENCE_FIELDS = ("name", "email")

#: CSV uploads are bounded the same way the roster imports are (PRD 42).
MAX_AUDIENCE_CSV_BYTES = 5 * 1024 * 1024

#: The run kind written for each audience mutation (see sgc.enums.RUN_KINDS).
AUDIENCE_RUNS = {
    "add": "campaign.audience.add",
    "remove": "campaign.audience.remove",
    "field": "campaign.audience.field",
    "import": "campaign.audience.import",
}


class AudienceError(ValueError):
    """An audience verb refused to write.

    ``code`` is stable; ``http_status`` maps it once, like CampaignError.
    """

    HTTP_STATUS = {
        "not_found": 404,
        "already_member": 409,
        "invalid_member": 422,
        "invalid_value": 422,
        "empty_selection": 422,
        "invalid_import": 422,
    }

    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        self.http_status = self.HTTP_STATUS.get(code, 422)
        super().__init__(message or code)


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


def _month_day(value: Any) -> str:
    """``12 Sep`` for the list provenance line, else an honest empty string."""
    if value in (None, ""):
        return ""
    if hasattr(value, "strftime"):
        try:
            return f"{value.day} {value.strftime('%b')}"
        except (AttributeError, ValueError):  # pragma: no cover - defensive
            return ""
    return ""


def _norm_header(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()


def first_recipient(audience: dict[str, Any]) -> Optional[dict[str, str]]:
    """The first person or organisation the campaign would actually email.

    Skipped rows (bounced, unsubscribed, already contacted, duplicate, no
    address) are not recipients, so they never stand in for one in the preview.
    """
    for row in audience.get("rows") or []:
        if not isinstance(row, dict) or row.get("skip"):
            continue
        email = _text(row.get("email"))
        if not email:
            continue
        name = _text(row.get("name"))
        return {
            "name": name or email,
            "first_name": name.split()[0] if name else "",
            "email": email,
        }
    return None


def _column(headers: list[str], *names: str) -> Optional[int]:
    """The first header index matching any of *names* (normalised)."""
    wanted = {_norm_header(name) for name in names}
    for index, header in enumerate(headers):
        if _norm_header(header) in wanted:
            return index
    return None


class CampaignStore:
    """Read and write path for one section's campaigns."""

    def __init__(self, kind: str = SECTION_KIND) -> None:
        self.kind = kind

    # -- view models ------------------------------------------------------

    @staticmethod
    def _member_count(row: dict[str, Any]) -> int:
        """The audience size: the stored list when there is one, else rules.

        A campaign created in a prior build has no ``members`` field and still
        counts its ``audience.roles`` / ``audience.kinds``; once the audience
        editor writes an explicit (even empty) list, that list is the truth.
        """
        if isinstance(row.get("members"), list):
            return len(row["members"])
        return audience_size(row)

    def _card(self, row: dict[str, Any]) -> dict[str, Any]:
        slug = _text(row.get("slug"))
        status = _text(row.get("status")) or "draft"
        delivery = row.get("delivery") or {}
        list_id = _text(row.get("list_id"))
        template_id = _text(row.get("template_id"))
        people = self._member_count(row)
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
        card["signup_url"] = _text(row.get("signup_url"))
        card["sender"] = row.get("sender") or {}
        card["members"] = row.get("members") or []
        card["state"] = pipeline.current_state(row)
        card["state_label"] = pipeline.STATE_LABELS.get(card["state"], card["state"])
        card["state_tone"] = pipeline.STATE_TONES.get(card["state"], "new")
        return card

    def references(self, slug: str) -> dict[str, Any]:
        return campaigns_repo.campaign_references(slug)

    # -- pipeline (PRD 46) ------------------------------------------------

    def set_delivery(self, slug: str, delivery: dict[str, Any]) -> dict[str, Any]:
        """Save the validated pace on the campaign row."""
        self._campaign_row(slug)
        return campaigns_repo.set_delivery(slug, delivery)

    def set_state(self, slug: str, state: str) -> dict[str, Any]:
        """Write one pipeline state; the caller has already checked the edge."""
        self._campaign_row(slug)
        return campaigns_repo.set_state(slug, state)

    def queue_view(
        self,
        slug: str,
        *,
        audience: Optional[dict[str, Any]] = None,
        now: Any = None,
        limit: int = 8,
    ) -> dict[str, Any]:
        """Tab 4's read model: this campaign's ledger rows plus recent passes."""
        row = self._campaign_row(slug)
        if audience is None:
            audience = self.audience(slug)
        return pipeline.queue_view(
            row,
            audience,
            events=outreach.events(slug),
            runs=runs_repo.list_for_slug(pipeline.WORKER_RUN_KIND, slug, limit=5),
            now=now,
            limit=limit,
        )

    def due_campaigns(self, now: Any = None) -> list[dict[str, Any]]:
        """Every queued/sending campaign, oldest start first.

        The worker still applies the window and interval through
        :func:`sgc.pipeline.next_send_at`; this only answers "may the worker look
        at it at all".  A campaign with no ``start_at`` is due immediately.
        """
        rows = campaigns_repo.list_campaigns()
        due: list[dict[str, Any]] = []
        for row in rows:
            state = pipeline.current_state(row)
            if state not in ("queued", "sending"):
                continue
            card = self.get(_text(row.get("slug")))
            if now is not None and pipeline.next_send_at(card, now) > now:
                continue
            due.append(card)
        due.sort(
            key=lambda card: (
                str((card.get("delivery") or {}).get("start_at") or ""),
                card["slug"],
            )
        )
        return due

    def render_message(
        self, slug: str, recipient: dict[str, Any]
    ) -> dict[str, Any]:
        """Render one outbound message for a recipient; writes nothing.

        The worker uses this only to build the message it hands to an injected
        sender (and to report what a dry run would send).  Nothing here sends.
        """
        row = self._campaign_row(slug)
        template_id = _text(row.get("template_id"))
        if not template_id:
            raise CampaignError(
                "template_missing", "This campaign has no template to render."
            )
        if not templates_store.exists(template_id):
            raise CampaignError(
                "template_missing",
                f"The bound template {template_id!r} has no file in GMailer/email.",
            )
        body = templates_store.read(template_id)
        subject = _text((row.get("email_defaults") or {}).get("subject"))
        values = pipeline.merge_values(row, recipient)
        plain = templates_store.read_plain_text(template_id)
        return {
            "campaign_slug": _text(row.get("slug")),
            "template_id": template_id,
            "template_file": f"{template_id}.html",
            "subject": pipeline.render(subject, values),
            "html": pipeline.render(body, values),
            "text": plain
            or "This email requires an HTML-compatible email client.",
        }

    # -- verbs ------------------------------------------------------------

    def create(self, doc: dict[str, Any]) -> dict[str, Any]:
        return campaigns_repo.create_campaign(doc)

    def rename(self, slug: str, name: str) -> dict[str, Any]:
        return campaigns_repo.rename_campaign(slug, name)

    def duplicate(self, slug: str) -> str:
        return campaigns_repo.duplicate_campaign(slug)

    def delete(self, slug: str, *, confirm: bool = False) -> dict[str, Any]:
        return campaigns_repo.delete_campaign(slug, confirm=confirm)

    # -- audience (PRD 44) ------------------------------------------------

    def _campaign_row(self, slug: str) -> dict[str, Any]:
        row = campaigns_repo.get_campaign(slug)
        if row is None:
            raise CampaignError("not_found", f"No campaign has the slug {slug!r}.")
        return row

    def _season_events(self, row: dict[str, Any]) -> list[dict[str, Any]]:
        """Email sends from the other campaigns in this campaign's season.

        The PRD says "in this season (by ``event_key`` prefix)".  The real ledger
        keys are ``legacy|<campaign>|<channel>|<email>`` and
        ``claim|<campaign>|<email>|<date>`` — they name a campaign, not a season,
        so the season is resolved here from the campaign's ``year`` and the
        event's own campaign row.  The pure breakdown still excludes this
        campaign by slug and by event key.
        """
        current = _text(row.get("slug"))
        season = _int(row.get("year"))
        campaigns = campaigns_repo.list_campaigns()
        names = {
            _text(item.get("slug")): _text(item.get("name"))
            for item in campaigns
            if item.get("slug")
        }
        season_slugs = [
            _text(item.get("slug"))
            for item in campaigns
            if item.get("slug")
            and _text(item.get("slug")) != current
            and (not season or _int(item.get("year")) == season)
        ]
        events: list[dict[str, Any]] = []
        for event in outreach.events_for_campaigns(season_slugs):
            copy = dict(event)
            copy["campaign_name"] = names.get(
                _text(copy.get("campaign_slug")), _text(copy.get("campaign_slug"))
            )
            events.append(copy)
        return events

    def _audience_view(self, row: dict[str, Any]) -> dict[str, Any]:
        """The read model Tab 1 renders; never writes."""
        slug = _text(row.get("slug"))
        refs = [item for item in row.get("members") or [] if isinstance(item, dict)]
        person_ids = [item.get("id") for item in refs if item.get("kind") == "person"]
        org_ids = [item.get("id") for item in refs if item.get("kind") == "org"]
        summary = audience_lib.audience_summary(
            row,
            people=people_repo.get_people(person_ids),
            organizations=orgs_repo.get_orgs(org_ids),
            suppressions=suppressions_repo.active_rows(),
            outreach_rows=self._season_events(row),
        )

        list_id = _text(row.get("list_id"))
        record = campaigns_repo.get_list(list_id) if list_id else None
        list_name = (
            _text(row.get("list_name"))
            or _text((record or {}).get("name"))
            or list_id
            or _text(row.get("name"))
        )
        kinds = {_text(item.get("kind")) for item in summary["rows"]}
        if kinds == {"person"}:
            domain_header = "First year"
        elif kinds == {"org"}:
            domain_header = "City"
        elif kinds:
            domain_header = "First year / City"
        else:
            domain_header = "First year"

        return {
            "campaign": {
                "slug": slug,
                "name": _text(row.get("name")) or slug,
                "year": row.get("year"),
            },
            "list": {
                "id": list_id,
                "name": list_name,
                "saved": record is not None,
                "source": _text((record or {}).get("source")),
                "built_at": _month_day((record or {}).get("built_at")),
                "used_by": campaigns_repo.count_for_list(list_id) if list_id else 0,
                "count": summary["audience"],
            },
            "audience": summary["audience"],
            "skipped": summary["skipped"],
            "will_send": summary["will_send"],
            "reasons": summary["reasons"],
            "rows": summary["rows"],
            "contacted_detail": summary["contacted_detail"],
            "contacted_hint": summary["contacted_hint"],
            "domain_header": domain_header,
            "empty": summary["audience"] == 0,
            "show_import": False,
            "preview": None,
            "import_counts": None,
        }

    def audience(self, slug: str) -> dict[str, Any]:
        """The audience tab's read model for one campaign."""
        return self._audience_view(self._campaign_row(slug))

    # -- template (PRD 45) ------------------------------------------------

    def template_view(
        self, slug: str, audience: Optional[dict[str, Any]] = None
    ) -> dict[str, Any]:
        """The template tab's read model: the file, the binding, the checks.

        Reads the filesystem and (for the "used by" count) the campaign rows;
        never writes.  A campaign whose ``template_id`` has no file still renders,
        with an honest "no file" state instead of an empty editor.
        """
        row = self._campaign_row(slug)
        template_id = _text(row.get("template_id"))
        record = (
            campaigns_repo.get_template_record(template_id) if template_id else None
        )
        name = (
            _text(row.get("template_name"))
            or _text((record or {}).get("name"))
            or template_id
        )
        subject = _text((row.get("email_defaults") or {}).get("subject"))
        files = templates_store.list_templates()
        has_file = bool(template_id) and templates_store.exists(template_id)
        body = templates_store.read(template_id) if has_file else ""
        plain = templates_store.read_plain_text(template_id) if has_file else None
        saved_at = None
        for item in files:
            if item["id"] == template_id:
                saved_at = item["saved_at"]
                break
        if audience is None:
            audience = self.audience(slug)
        checks = (
            template_checks.check_template(body, subject, plain_text=plain)
            if has_file
            else []
        )
        return {
            "campaign": {
                "slug": _text(row.get("slug")),
                "name": _text(row.get("name")) or _text(row.get("slug")),
                "year": row.get("year"),
            },
            "id": template_id,
            "name": name,
            "subject": subject,
            "has": bool(template_id),
            "has_file": has_file,
            "file": f"{template_id}.html" if template_id else "",
            "html": body,
            "bytes": len(body.encode("utf-8")),
            "saved_at": saved_at,
            "saved_label": (
                saved_at.strftime("%d %b %H:%M") if saved_at is not None else ""
            ),
            "templates": [
                {**item, "selected": item["id"] == template_id} for item in files
            ],
            "used_by": (
                campaigns_repo.count_for_template(template_id) if template_id else 0
            ),
            "recipients": _int(audience.get("audience")),
            "recipient": first_recipient(audience),
            "checks": checks,
            "errors": template_checks.count_level(checks, template_checks.ERROR),
            "warnings": template_checks.count_level(checks, template_checks.WARN),
            "fields": template_checks.KNOWN_FIELDS,
        }

    def bind_template(
        self, slug: str, name: str, subject: Optional[str] = None
    ) -> dict[str, Any]:
        """Point the campaign at an existing template file (PRD 45)."""
        self._campaign_row(slug)
        clean = templates_store.normalize_name(name)
        if not templates_store.exists(clean):
            raise CampaignError(
                "template_not_found", f"No template file is named {clean}.html."
            )
        row = campaigns_repo.set_template(slug, clean, clean, subject=subject)
        campaigns_repo.save_template_record(clean, clean, file=f"{clean}.html")
        return row

    def template_saved(
        self, slug: str, template_id: str, *, subject: Optional[str] = None
    ) -> None:
        """Record a saved file; update the subject only for its own campaign."""
        clean = templates_store.normalize_name(template_id)
        campaigns_repo.save_template_record(clean, clean, file=f"{clean}.html")
        if not slug or subject is None:
            return
        row = self._campaign_row(slug)
        if _text(row.get("template_id")) != clean:
            return
        campaigns_repo.set_template(
            slug,
            clean,
            _text(row.get("template_name")) or clean,
            subject=subject,
        )

    def duplicate_template(self, slug: str, name: str) -> str:
        """Copy the file and rebind this campaign to the copy (PRD 45)."""
        self._campaign_row(slug)
        new_id = templates_store.duplicate(name)
        campaigns_repo.save_template_record(new_id, new_id, file=f"{new_id}.html")
        campaigns_repo.set_template(slug, new_id, new_id, subject=None)
        return new_id

    def _write_members(
        self,
        row: dict[str, Any],
        members: list[dict[str, Any]],
        *,
        source: str,
    ) -> dict[str, Any]:
        """Write the campaign's list and the durable list record together."""
        slug = _text(row.get("slug"))
        list_id = _text(row.get("list_id"))
        list_name = _text(row.get("list_name"))
        if not list_id:
            list_id = f"list-{slug}"
            list_name = list_name or _text(row.get("name")) or list_id
        updated = campaigns_repo.set_audience(
            slug, members, list_id=list_id, list_name=list_name
        )
        campaigns_repo.save_list(
            list_id,
            list_name or list_id,
            source=source,
            campaign_slug=slug,
            members=members,
        )
        return updated

    def _audit(self, verb: str, slug: str, counts: dict[str, Any]) -> None:
        run_id = runs_repo.start_run(
            AUDIENCE_RUNS[verb], {"by": "local", "slug": slug}
        )
        runs_repo.finish_run(run_id, "ok", counts=counts)

    def _resolve_add(
        self,
        *,
        kind: str,
        member_id: str,
        name: str,
        email: str,
        org_kind: str,
    ) -> tuple[str, dict[str, Any]]:
        """Resolve the add row to one existing roster row; never creates one."""
        clean_kind = _text(kind).lower()
        if clean_kind.startswith("org"):
            clean_kind = "org"
        elif clean_kind in ("", "person", "people", "volunteer"):
            clean_kind = "person"
        else:
            raise AudienceError(
                "invalid_member", f"{kind!r} is not a person or organization."
            )

        if member_id:
            document = (
                people_repo.get_person(member_id)
                if clean_kind == "person"
                else orgs_repo.get_org(member_id)
            )
            if document is None:
                raise AudienceError(
                    "invalid_member", "No roster row has that id."
                )
            return clean_kind, document

        clean_name = _text(name)
        clean_email = _text(email)
        if not clean_name and not clean_email:
            raise AudienceError(
                "invalid_value", "Add a name or an email address."
            )
        if clean_kind == "person":
            document = people_repo.find_person_match(
                name=clean_name, email=clean_email
            )
        else:
            document = orgs_repo.find_org_match(
                name=clean_name, email=clean_email, kind=_text(org_kind) or None
            )
        if document is None:
            what = clean_name or clean_email
            raise AudienceError(
                "invalid_member",
                f"No roster row matches {what!r}. Add them to the roster first; "
                "a campaign list stores ids, not copies.",
            )
        return clean_kind, document

    def audience_add(
        self,
        slug: str,
        *,
        kind: str = "person",
        member_id: str = "",
        name: str = "",
        email: str = "",
        org_kind: str = "",
    ) -> dict[str, Any]:
        """Add one existing roster row to the campaign's list."""
        row = self._campaign_row(slug)
        clean_kind, document = self._resolve_add(
            kind=kind,
            member_id=member_id,
            name=name,
            email=email,
            org_kind=org_kind,
        )
        identifier = str(document["_id"])
        members = [dict(item) for item in row.get("members") or [] if isinstance(item, dict)]
        if any(
            _text(item.get("kind")) == clean_kind
            and str(item.get("id")) == identifier
            for item in members
        ):
            raise AudienceError(
                "already_member", "That roster row is already on this list."
            )
        members.append({"kind": clean_kind, "id": document["_id"]})
        self._write_members(row, members, source="manual")
        self._audit(
            "add",
            slug,
            {"members_added": 1, "audience": len(members)},
        )
        return self.audience(slug)

    def audience_remove(self, slug: str, ids: Iterable[str]) -> dict[str, Any]:
        """Remove membership only: the roster row is never touched."""
        row = self._campaign_row(slug)
        wanted = {_text(value) for value in ids if _text(value)}
        if not wanted:
            raise AudienceError("empty_selection", "Choose at least one row to remove.")
        kept: list[dict[str, Any]] = []
        removed = 0
        for item in row.get("members") or []:
            if not isinstance(item, dict):
                continue
            key = f"{_text(item.get('kind'))}:{_text(item.get('id'))}"
            if key in wanted or _text(item.get("id")) in wanted:
                removed += 1
                continue
            kept.append(dict(item))
        if not removed:
            raise AudienceError(
                "not_found", "None of those rows are on this campaign's list."
            )
        self._write_members(row, kept, source="manual")
        self._audit(
            "remove",
            slug,
            {"members_removed": removed, "audience": len(kept)},
        )
        return self.audience(slug)

    def _find_member(
        self, row: dict[str, Any], member_id: str
    ) -> tuple[str, dict[str, Any]]:
        wanted = _text(member_id)
        for item in row.get("members") or []:
            if not isinstance(item, dict):
                continue
            if _text(item.get("id")) == wanted:
                return _text(item.get("kind")), item
        raise AudienceError(
            "not_found", "That row is not a member of this campaign's list."
        )

    def audience_update_field(
        self, slug: str, member_id: str, field_name: str, raw_value: Any
    ) -> dict[str, Any]:
        """Edit one roster cell in place; the campaign list is unchanged."""
        row = self._campaign_row(slug)
        kind, member = self._find_member(row, member_id)
        clean_field_name = _text(field_name)
        if clean_field_name not in AUDIENCE_FIELDS:
            raise AudienceError(
                "invalid_value", f"{field_name!r} is not an editable audience field."
            )
        roster_kind = "volunteer" if kind == "person" else "nonprofit"
        try:
            value = clean_field(roster_kind, clean_field_name, raw_value)
        except FieldError as exc:
            raise AudienceError("invalid_value", str(exc)) from None
        if kind == "person":
            updated = PeopleStore().update(str(member.get("id")), clean_field_name, value)
        elif kind == "org":
            updated = OrganizationsStore().update(
                str(member.get("id")), clean_field_name, value
            )
        else:  # pragma: no cover - _find_member only returns known kinds
            raise AudienceError("invalid_member", "Unknown member kind.")
        if updated is None:
            raise AudienceError("not_found", "That roster row no longer exists.")
        self._audit("field", slug, {"fields": 1})
        return {
            "kind": kind,
            "id": str(member.get("id")),
            "name": _text(updated.get("name")),
            "email": _text(updated.get("email")),
        }

    def _scan_import(self, row: dict[str, Any], text: str) -> dict[str, Any]:
        """Parse and match a CSV without writing: the dry-run diff."""
        from app.rosters import FieldError as CsvError
        from app.rosters import parse_csv

        if not text.strip():
            raise AudienceError("invalid_import", "The file is empty.")
        if len(text.encode("utf-8")) > MAX_AUDIENCE_CSV_BYTES:
            raise AudienceError(
                "invalid_import", "The file is larger than the 5 MB import limit."
            )
        try:
            headers, body = parse_csv(text)
        except CsvError as exc:
            raise AudienceError("invalid_import", str(exc)) from None
        name_col = _column(headers, "name", "full name", "organization")
        email_col = _column(headers, "email", "e mail", "email address")
        kind_col = _column(headers, "kind", "type")
        org_kind_col = _column(headers, "org kind", "organization kind")
        if name_col is None and email_col is None:
            raise AudienceError(
                "invalid_import", "The CSV needs a Name or an Email column."
            )

        existing = {
            (_text(item.get("kind")), str(item.get("id")))
            for item in row.get("members") or []
            if isinstance(item, dict)
        }
        seen: set[tuple[str, str]] = set()
        results: list[dict[str, Any]] = []
        new_refs: list[dict[str, Any]] = []
        counts = {
            "new": 0,
            "already": 0,
            "unknown": 0,
            "duplicate": 0,
            "error": 0,
        }

        def cell(values: list[str], index: Optional[int]) -> str:
            if index is None or index < 0 or index >= len(values):
                return ""
            return str(values[index]).strip()

        for offset, values in enumerate(body):
            number = offset + 2
            name = cell(values, name_col)
            email = cell(values, email_col)
            raw_kind = cell(values, kind_col).lower()
            kind = "org" if raw_kind.startswith("org") else "person"
            result: dict[str, Any] = {
                "row": number,
                "name": name,
                "email": email,
                "kind": kind,
                "result": "",
                "message": "",
            }
            if not name and not email:
                counts["error"] += 1
                result["result"] = "error"
                result["message"] = "Name or Email is required"
                results.append(result)
                continue
            if kind == "person":
                document = people_repo.find_person_match(name=name, email=email)
            else:
                document = orgs_repo.find_org_match(
                    name=name,
                    email=email,
                    kind=cell(values, org_kind_col) or None,
                )
            if document is None:
                counts["unknown"] += 1
                result["result"] = "unknown"
                result["message"] = "not on the roster"
                results.append(result)
                continue
            identifier = str(document["_id"])
            key = (kind, identifier)
            if key in existing:
                counts["already"] += 1
                result["result"] = "already"
                result["message"] = "already on this list"
            elif key in seen:
                counts["duplicate"] += 1
                result["result"] = "duplicate"
                result["message"] = "same roster row twice in the file"
            else:
                counts["new"] += 1
                seen.add(key)
                new_refs.append({"kind": kind, "id": document["_id"]})
                result["result"] = "new"
                result["message"] = "will be added"
            results.append(result)

        return {
            "rows": results,
            "counts": counts,
            "new_refs": new_refs,
            "new_count": counts["new"],
            "raw": text,
        }

    def audience_import_preview(self, slug: str, text: str) -> dict[str, Any]:
        """The dry run: show exactly what Apply would add, write nothing."""
        row = self._campaign_row(slug)
        preview = self._scan_import(row, text)
        view = self._audience_view(row)
        view["show_import"] = True
        view["preview"] = preview
        return view

    def audience_import_apply(self, slug: str, text: str) -> dict[str, Any]:
        """Write the rows the dry run marked new; unknown rows stay unknown."""
        row = self._campaign_row(slug)
        preview = self._scan_import(row, text)
        if preview["new_refs"]:
            members = [
                dict(item)
                for item in row.get("members") or []
                if isinstance(item, dict)
            ]
            members.extend(preview["new_refs"])
            self._write_members(row, members, source="import")
            self._audit(
                "import",
                slug,
                {
                    "members_added": preview["counts"]["new"],
                    "already": preview["counts"]["already"],
                    "unknown": preview["counts"]["unknown"],
                    "duplicate": preview["counts"]["duplicate"],
                },
            )
        view = self.audience(slug)
        view["import_counts"] = dict(preview["counts"])
        return view


def get_campaign_store() -> CampaignStore:
    return CampaignStore()


__all__ = [
    "AUDIENCE_FIELDS",
    "AUDIENCE_RUNS",
    "AudienceError",
    "CampaignError",
    "CampaignStore",
    "MAX_AUDIENCE_CSV_BYTES",
    "MEMBER_KINDS",
    "SECTION_KIND",
    "audience_size",
    "first_recipient",
    "get_campaign_store",
    "interval_label",
    "window_label",
]
