"""Settings screens.

PRD 41 ships the facts screen only: one form for every fact in ``facts.yaml``,
a "used by" line per field, and the publish block.  The console never publishes
to WordPress; the CLI writes ``dist/facts.json`` and the site pulls it.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Mapping, Optional

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.datastructures import FormData

from app.templating import templates
from sgc.facts import (
    Facts,
    FactsError,
    clear_cache,
    load_facts,
    validate_facts,
    write_facts,
)

router = APIRouter()

#: What reads each fact.  These are the downstream artefacts named on the
#: design's "What depends on this" card, narrowed to the merge field used.
FIELD_USED_BY: dict[str, str] = {
    "event.name": "10 email templates · 26 channel copies · WordPress facts.json",
    "event.year": "10 email templates (subjects) · WordPress facts.json",
    "event.dates": "10 email templates ({{ event_dates }}) · 26 channel copies",
    "event.venue": "10 email templates ({{ venue_line }}) · 26 channel copies · print flyer",
    "event.format": "10 email templates · WordPress facts.json",
    "event.volunteer_target": "Volunteer report (PRD 49) — signups against the target",
    "org.legal_name": "Acknowledgment letters · grant forms · WordPress facts.json",
    "org.ein": "Acknowledgment letters · grant forms · WordPress facts.json",
    "org.status": "Acknowledgment letters · grant forms",
    "org.address": "Acknowledgment letters · grant forms",
    "org.founded": "Grant forms · WordPress facts.json",
    "links.site": "Email footers · WordPress facts.json",
    "links.donate": "Donation emails · WordPress facts.json",
    "links.apply": "Nonprofit invite templates",
    "links.volunteer_signup": "Volunteer invite templates",
    "contact.email": "Email footer · WordPress facts.json",
    "contact.phone": "Acknowledgment letters",
    "tiers": "Sponsorship deck · sponsor emails",
}

TEXT_FIELDS = (
    "event_name",
    "event_year",
    "start_date",
    "end_date",
    "venue_name",
    "venue_address",
    "venue_city",
    "venue_state",
    "venue_zip",
    "event_format",
    "volunteer_target",
    "org_legal_name",
    "org_ein",
    "org_status",
    "org_founded",
    "address_line1",
    "address_city",
    "address_state",
    "address_zip",
    "link_site",
    "link_donate",
    "link_apply",
    "link_volunteer_signup",
    "contact_email",
    "contact_phone",
)

VENUE_FIELDS = (
    "venue_name",
    "venue_address",
    "venue_city",
    "venue_state",
    "venue_zip",
)

TIER_NAME = re.compile(r"^tier_name_(\d+)$")
TIER_AMOUNT = re.compile(r"^tier_amount_(\d+)$")


def _values_from_facts(facts: Facts) -> dict[str, Any]:
    venue = facts.event.venue
    dates = facts.event.dates
    return {
        "event_name": facts.event.name,
        "event_year": str(facts.event.year),
        "start_date": dates.start.isoformat() if dates.start else "",
        "end_date": dates.end.isoformat() if dates.end else "",
        "venue_name": venue.name if venue else "",
        "venue_address": venue.address if venue else "",
        "venue_city": venue.city if venue else "",
        "venue_state": venue.state if venue else "",
        "venue_zip": venue.zip if venue else "",
        "event_format": facts.event.format,
        "volunteer_target": (
            str(facts.event.volunteer_target)
            if facts.event.volunteer_target is not None
            else ""
        ),
        "org_legal_name": facts.org.legal_name,
        "org_ein": facts.org.ein,
        "org_status": facts.org.status,
        "org_founded": str(facts.org.founded),
        "address_line1": facts.org.address.line1,
        "address_city": facts.org.address.city,
        "address_state": facts.org.address.state,
        "address_zip": facts.org.address.zip,
        "link_site": facts.links.site,
        "link_donate": facts.links.donate,
        "link_apply": facts.links.apply,
        "link_volunteer_signup": facts.links.volunteer_signup,
        "contact_email": facts.contact.email,
        "contact_phone": facts.contact.phone or "",
        "tiers": [
            {"name": tier.name, "amount": str(tier.amount)}
            for tier in facts.tiers
        ],
        "venue_is_set": venue is not None,
    }


def _tier_indices(form: FormData) -> list[int]:
    found: set[int] = set()
    for key in form.keys():
        for pattern in (TIER_NAME, TIER_AMOUNT):
            match = pattern.match(str(key))
            if match:
                found.add(int(match.group(1)))
    return sorted(found)


def _values_from_form(form: FormData, base: Mapping[str, Any]) -> dict[str, Any]:
    values = dict(base)
    for field in TEXT_FIELDS:
        if field in form:
            values[field] = str(form.get(field) or "").strip()
    indices = _tier_indices(form)
    if indices:
        values["tiers"] = [
            {
                "name": str(form.get(f"tier_name_{index}") or "").strip(),
                "amount": str(form.get(f"tier_amount_{index}") or "").strip(),
            }
            for index in indices
        ]
    values["venue_is_set"] = any(values[field] for field in VENUE_FIELDS)
    return values


def _whole_number(raw: str, key: str) -> int:
    try:
        return int(raw)
    except (TypeError, ValueError):
        raise FactsError(
            f"facts.yaml: {key}: {raw!r} is not a whole number"
        ) from None


def _optional_whole_number(raw: str, key: str) -> Optional[int]:
    """An empty field clears the fact; anything else must be a whole number."""
    if not raw:
        return None
    return _whole_number(raw, key)


def _iso_date(raw: str, key: str) -> Optional[date]:
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise FactsError(
            f"facts.yaml: {key}: {raw!r} is not a YYYY-MM-DD date"
        ) from None


def _venue_from_values(values: Mapping[str, Any]) -> Optional[dict[str, str]]:
    venue = {field: str(values[field]).strip() for field in VENUE_FIELDS}
    if not any(venue.values()):
        return None
    if not venue["venue_name"]:
        raise FactsError(
            "facts.yaml: event.venue.name: a name is required once any "
            "venue field is set"
        )
    return {
        "name": venue["venue_name"],
        "address": venue["venue_address"],
        "city": venue["venue_city"],
        "state": venue["venue_state"],
        "zip": venue["venue_zip"],
    }


def _tiers_from_values(rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    tiers: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        name = row["name"].strip()
        amount = row["amount"].strip()
        if not name and not amount:
            continue
        if not name:
            raise FactsError(
                f"facts.yaml: tiers.{index}.name: a tier name is required"
            )
        tiers.append(
            {
                "name": name,
                "amount": _whole_number(amount, f"tiers.{index}.amount"),
            }
        )
    return tiers


def _payload_from_values(values: Mapping[str, Any], current: Facts) -> dict[str, Any]:
    payload = current.model_dump(mode="python")
    payload["event"]["name"] = values["event_name"]
    payload["event"]["year"] = _whole_number(values["event_year"], "event.year")
    payload["event"]["dates"]["start"] = _iso_date(
        values["start_date"], "event.dates.start"
    )
    payload["event"]["dates"]["end"] = _iso_date(
        values["end_date"], "event.dates.end"
    )
    payload["event"]["venue"] = _venue_from_values(values)
    payload["event"]["format"] = values["event_format"]
    payload["event"]["volunteer_target"] = _optional_whole_number(
        values["volunteer_target"], "event.volunteer_target"
    )
    payload["org"]["legal_name"] = values["org_legal_name"]
    payload["org"]["ein"] = values["org_ein"]
    payload["org"]["status"] = values["org_status"]
    payload["org"]["founded"] = _whole_number(
        values["org_founded"], "org.founded"
    )
    payload["org"]["address"]["line1"] = values["address_line1"]
    payload["org"]["address"]["city"] = values["address_city"]
    payload["org"]["address"]["state"] = values["address_state"]
    payload["org"]["address"]["zip"] = values["address_zip"]
    payload["links"]["site"] = values["link_site"]
    payload["links"]["donate"] = values["link_donate"]
    payload["links"]["apply"] = values["link_apply"]
    payload["links"]["volunteer_signup"] = values["link_volunteer_signup"]
    payload["contact"]["email"] = values["contact_email"]
    payload["contact"]["phone"] = values["contact_phone"] or None
    payload["tiers"] = _tiers_from_values(values["tiers"])
    return payload


def _context(
    facts: Facts,
    values: Mapping[str, Any],
    *,
    saved: bool = False,
    error: Optional[str] = None,
) -> dict[str, Any]:
    return {
        "facts": facts,
        "values": values,
        "used_by": FIELD_USED_BY,
        "saved": saved,
        "error": error,
        "active_nav": "settings.facts",
        "crumbs": ["Settings", "Facts"],
    }


def _facts_error(request: Request, exc: FactsError) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "errors/facts.html",
        {
            "error": str(exc),
            "active_nav": "settings.facts",
            "crumbs": ["Settings", "Facts"],
        },
        status_code=500,
    )


@router.get("/settings/facts", response_class=HTMLResponse)
def facts_screen(request: Request, saved: Optional[str] = None) -> Response:
    """Render the facts form from the file on disk."""
    try:
        facts = load_facts()
    except FactsError as exc:
        return _facts_error(request, exc)
    return templates.TemplateResponse(
        request,
        "settings/facts.html",
        _context(facts, _values_from_facts(facts), saved=bool(saved)),
    )


@router.post("/settings/facts", response_class=HTMLResponse)
async def facts_save(request: Request) -> Response:
    """Validate the form, atomically write ``facts.yaml`` and redirect."""
    try:
        current = load_facts()
    except FactsError as exc:
        return _facts_error(request, exc)

    form = await request.form()
    values = _values_from_form(form, _values_from_facts(current))
    try:
        facts = validate_facts(_payload_from_values(values, current))
        write_facts(facts)
    except (FactsError, OSError) as exc:
        return templates.TemplateResponse(
            request,
            "settings/facts.html",
            _context(current, values, error=str(exc)),
            status_code=400,
        )
    clear_cache()
    return RedirectResponse(url="/settings/facts?saved=1", status_code=303)
