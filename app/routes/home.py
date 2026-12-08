"""Home route: the console opens on the volunteer roster."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import RedirectResponse

router = APIRouter()


@router.get("/", include_in_schema=False)
def index() -> RedirectResponse:
    """Send the bare origin to the section this PRD ships."""
    return RedirectResponse(url="/volunteers", status_code=307)
