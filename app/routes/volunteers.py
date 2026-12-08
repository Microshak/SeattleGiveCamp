"""Volunteers section.

PRD 40 ships the empty roster only; PRD 42 adds real data and edits.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from app.templating import templates

router = APIRouter()


@router.get("/volunteers", response_class=HTMLResponse)
def roster(request: Request) -> HTMLResponse:
    """Render the roster shell with an honest empty state."""
    return templates.TemplateResponse(
        request,
        "volunteers/roster.html",
        {
            "items": [],
            "total": 0,
            "active_nav": "volunteers.roster",
            "crumbs": ["Volunteers", "Roster"],
        },
    )
