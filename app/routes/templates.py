"""Campaign template tab: bind, save, duplicate, preview (PRD 45).

The template is a file under ``GMailer/email``; this module is the HTTP surface
around :mod:`sgc.templates_store` and :mod:`sgc.template_checks`.  Nothing here
sends mail: the preview is a rendered iframe, the save writes a file (with a
timestamped backup), and duplicate copies a file so editing a shared template
never surprises another campaign.

The preview substitutes the eight merge fields with the campaign's first real
recipient and with the Jinja globals ``venue_line`` / ``event_dates`` from
``app.templating`` (which read ``facts.yaml``).  It never types a date or a
venue itself.
"""

from __future__ import annotations

import html as html_lib
import re
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.campaign_stores import (
    CampaignError,
    CampaignStore,
    first_recipient,
    get_campaign_store,
)
from app.templating import templates
from sgc import templates_store
from sgc.facts import load_facts

router = APIRouter()

CRUMBS = ["Volunteers", "Campaigns"]

FIELD_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_.]*)\s*\}\}")


def _back(slug: str) -> str:
    return f"/volunteers/campaigns/{slug}?tab=2"


def _error_page(
    request: Request,
    message: str,
    *,
    back_url: str = "/volunteers/campaigns",
    back_label: str = "the campaigns",
    status_code: int = 422,
) -> HTMLResponse:
    """The styled "not saved" page, never a traceback or a JSON blob."""
    return templates.TemplateResponse(
        request,
        "errors/campaign.html",
        {
            "message": message,
            "back_url": back_url,
            "back_label": back_label,
            "active_nav": "volunteers.campaigns",
            "crumbs": CRUMBS,
        },
        status_code=status_code,
    )


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail="Campaign not found")


# ---------------------------------------------------------------------------
# Merge fields
# ---------------------------------------------------------------------------


def merge_values(recipient: Optional[dict[str, Any]] = None) -> dict[str, str]:
    """The eight merge fields, filled from one recipient and ``facts.yaml``.

    ``venue_line`` and ``event_dates`` are the Jinja globals registered in
    :mod:`app.templating`; calling them (through ``str``) is what makes the
    preview follow a fact saved on ``/settings/facts`` on the next request.
    A fact that is empty (e.g. ``links.volunteer_signup``) is left as the empty
    string, and :func:`_merge` keeps the token visible rather than printing a
    silent blank.  ``ask_amount`` has no fact of its own, so it also stays
    visible until a caller supplies one.
    """
    facts = load_facts()
    name = str((recipient or {}).get("name") or "").strip()
    first = name.split()[0] if name else ""
    venue = str(templates.env.globals["venue_line"])
    dates = str(templates.env.globals["event_dates"])
    return {
        "first_name": first,
        "org_name": name,
        "event_dates": dates,
        "venue_line": venue,
        "signup_link": facts.links.volunteer_signup or facts.links.apply,
        "donate_link": facts.links.donate,
        "ask_amount": "",
        "unsubscribe_url": (
            f"mailto:{facts.contact.email}?subject=unsubscribe"
            if facts.contact.email
            else ""
        ),
    }


def _merge(body: str, values: dict[str, str]) -> str:
    """Replace known ``{{field}}`` tokens; leave unknown and empty ones visible."""
    def replace(match: re.Match[str]) -> str:
        value = values.get(match.group(1), "")
        return value if value else match.group(0)

    return FIELD_RE.sub(replace, body)


def preview_document(
    body: str, recipient: Optional[dict[str, Any]] = None
) -> str:
    """Render one preview document: the email plus a thin console-only bar.

    The bar is the preview's facts footer (the design has one under the mail
    box): it names the venue and dates the merge fields resolve to, and who the
    preview is rendered as.  It is labelled as console chrome, so it is never
    mistaken for part of the email.
    """
    values = merge_values(recipient)
    rendered = _merge(body or "", values)
    bits = [
        "Console preview",
        f"venue: {values['venue_line']}",
        f"dates: {values['event_dates']}",
        f"as {recipient['name']}" if recipient else "no recipient yet",
        "not part of the email",
    ]
    note = " · ".join(bits)
    bar = (
        '<div style="max-width:600px;margin:18px auto 0;padding:8px 12px;'
        "border:1px dashed #8a93b2;border-radius:6px;background:#1a1f33;"
        "color:#c9d0ea;font:11px/1.5 Arial,sans-serif;text-align:center\">"
        f"{html_lib.escape(note)}</div>"
    )
    endings = list(re.finditer(r"</body\s*>", rendered, re.IGNORECASE))
    if endings:
        index = endings[-1].start()
        return rendered[:index] + bar + rendered[index:]
    return rendered + bar


def _recipient_for(
    store: CampaignStore, campaign: str
) -> Optional[dict[str, Any]]:
    """The first real recipient of *campaign*, or ``None`` when it has none."""
    if not campaign:
        return None
    return first_recipient(store.audience(campaign))


# ---------------------------------------------------------------------------
# The binding: POST /campaigns/{slug}/template
# ---------------------------------------------------------------------------


@router.post("/campaigns/{slug}/template", response_class=HTMLResponse)
async def bind_template(
    request: Request,
    slug: str,
    store: CampaignStore = Depends(get_campaign_store),
) -> Response:
    """Point the campaign at an existing template file (writes ``template_id``)."""
    form = await request.form()
    name = str(form.get("template") or "")
    subject = form.get("subject")
    try:
        store.bind_template(
            slug,
            name,
            str(subject) if subject is not None else None,
        )
    except CampaignError as exc:
        if exc.code == "not_found":
            raise _not_found() from None
        return _error_page(
            request, str(exc), back_url=_back(slug), back_label="the campaign"
        )
    except templates_store.TemplateError as exc:
        return _error_page(
            request,
            str(exc),
            back_url=_back(slug),
            back_label="the campaign",
            status_code=exc.http_status,
        )
    return RedirectResponse(url=f"{_back(slug)}&template=bound", status_code=303)


# ---------------------------------------------------------------------------
# Saving the file: POST /templates/{name}/save
# ---------------------------------------------------------------------------


@router.post("/templates/{name:path}/save", response_class=HTMLResponse)
async def save_template(
    request: Request,
    name: str,
    store: CampaignStore = Depends(get_campaign_store),
) -> Response:
    """Write the editor's HTML to disk, keeping the previous version in ``.bak``."""
    form = await request.form()
    campaign = str(form.get("campaign") or "").strip()
    subject = form.get("subject")
    body = str(form.get("html") or "")
    try:
        clean = templates_store.normalize_name(name)
        if campaign:
            store.get(campaign)  # refuse before writing if the campaign is gone
        templates_store.write(clean, body)
        if campaign:
            store.template_saved(
                campaign,
                clean,
                subject=str(subject) if subject is not None else None,
            )
    except templates_store.TemplateError as exc:
        return _error_page(
            request,
            str(exc),
            back_url=_back(campaign) if campaign else "/volunteers/campaigns",
            back_label="the campaign" if campaign else "the campaigns",
            status_code=exc.http_status,
        )
    except CampaignError as exc:
        if exc.code == "not_found":
            raise _not_found() from None
        return _error_page(
            request, str(exc), back_url=_back(campaign), back_label="the campaign"
        )
    if campaign:
        return RedirectResponse(
            url=f"{_back(campaign)}&template=saved", status_code=303
        )
    return RedirectResponse(url="/volunteers/campaigns?template=saved", status_code=303)


# ---------------------------------------------------------------------------
# Duplicating a shared template: POST /templates/{name}/duplicate
# ---------------------------------------------------------------------------


@router.post("/templates/{name:path}/duplicate", response_class=HTMLResponse)
async def duplicate_template(
    request: Request,
    name: str,
    store: CampaignStore = Depends(get_campaign_store),
) -> Response:
    """Copy the file and, when a campaign is given, point it at the copy."""
    form = await request.form()
    campaign = str(form.get("campaign") or "").strip()
    try:
        clean = templates_store.normalize_name(name)
        if campaign:
            store.duplicate_template(campaign, clean)
        else:
            templates_store.duplicate(clean)
    except templates_store.TemplateError as exc:
        return _error_page(
            request,
            str(exc),
            back_url=_back(campaign) if campaign else "/volunteers/campaigns",
            back_label="the campaign" if campaign else "the campaigns",
            status_code=exc.http_status,
        )
    except CampaignError as exc:
        if exc.code == "not_found":
            raise _not_found() from None
        return _error_page(
            request, str(exc), back_url=_back(campaign), back_label="the campaign"
        )
    if campaign:
        return RedirectResponse(
            url=f"{_back(campaign)}&template=duplicated", status_code=303
        )
    return RedirectResponse(url="/volunteers/campaigns?duplicated=1", status_code=303)


# ---------------------------------------------------------------------------
# Preview: GET renders the file, POST renders the editor's unsaved HTML
# ---------------------------------------------------------------------------


@router.get("/templates/{name:path}/preview", response_class=HTMLResponse)
def preview_template(
    request: Request,
    name: str,
    campaign: str = "",
    store: CampaignStore = Depends(get_campaign_store),
) -> Response:
    """The saved file, rendered for the preview iframe."""
    try:
        clean = templates_store.normalize_name(name)
        body = templates_store.read(clean)
        recipient = _recipient_for(store, campaign.strip())
    except templates_store.TemplateError as exc:
        return _error_page(
            request,
            str(exc),
            status_code=exc.http_status,
        )
    except CampaignError as exc:
        if exc.code == "not_found":
            raise _not_found() from None
        return _error_page(request, str(exc))
    return HTMLResponse(preview_document(body, recipient))


@router.post("/templates/{name:path}/preview", response_class=HTMLResponse)
async def preview_edited_template(
    request: Request,
    name: str,
    campaign: str = "",
    store: CampaignStore = Depends(get_campaign_store),
) -> Response:
    """The editor's current HTML, rendered without writing anything."""
    form = await request.form()
    posted = form.get("html")
    campaign = str(form.get("campaign") or campaign).strip()
    try:
        clean = templates_store.normalize_name(name)
        body = str(posted) if posted is not None else templates_store.read(clean)
        recipient = _recipient_for(store, campaign)
    except templates_store.TemplateError as exc:
        return _error_page(
            request,
            str(exc),
            status_code=exc.http_status,
        )
    except CampaignError as exc:
        if exc.code == "not_found":
            raise _not_found() from None
        return _error_page(request, str(exc))
    return HTMLResponse(preview_document(body, recipient))


__all__ = ["merge_values", "preview_document", "router"]
