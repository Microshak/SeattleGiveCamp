"""Integrations screen.

PRD 52: one page for every outside system this console touches, grouped by
category, with a stat row, a broken-count sidebar badge, and two POST actions —
Test all and one tile's test.  GET reuses the last pass for a minute so a glance
at the page does not re-probe every socket; both POSTs always probe afresh.
"""

from __future__ import annotations

import time
from typing import Any, Mapping, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, Response

from app.templating import templates
from sgc import integrations
from sgc.integrations import CheckResult, Integration

router = APIRouter()

#: The design's state words, lower-case inside chips.
STATE_LABELS: dict[str, str] = {
    "connected": "connected",
    "needs_attention": "needs attention",
    "broken": "broken",
    "not_configured": "not configured",
    "retired": "retired",
    "manual": "manual",
    "not_ours": "not ours",
}

#: ``st-slate`` appears in the mockup but has no rule in console.css; the
#: slate token pair is what ``st-new`` paints, so the retired/not-ours rows use
#: ``st-new`` rather than an invisible class.
STATE_CHIP_TONES: dict[str, str] = {
    "connected": "green",
    "needs_attention": "amber",
    "broken": "red",
    "not_configured": "new",
    "retired": "new",
    "manual": "amber",
    "not_ours": "new",
}

#: Icon colours copied from the mockup's inline styles, per tile tone.
ICON_STYLES: dict[str, str] = {
    "green": "background:#0b2f22;border:1px solid #1c5c45;color:#63e0ae",
    "amber": "background:#33280c;border:1px solid #5e4a15;color:#e8c274",
    "red": "background:#3a1519;border:1px solid #6d2229;color:#f0929c",
    "slate": "background:#1d2338;border:1px solid #2f3a5c;color:#8f9cc0",
}


def _icon_tone(integration: Integration, state: str) -> str:
    """Current state wins for probed rows; fixed rows keep their design tone."""
    return {
        "connected": "green",
        "needs_attention": "amber",
        "broken": "red",
        "not_configured": "slate",
    }.get(state, integration.tone)


def _tiles(results: Mapping[str, CheckResult]) -> list[dict[str, Any]]:
    """Build the presentation rows; the registry is the only source."""
    tiles: list[dict[str, Any]] = []
    for integration in integrations.registry():
        result = results.get(integration.key) or integrations.run_check(integration)
        tone = _icon_tone(integration, result.state)
        tiles.append(
            {
                "key": integration.key,
                "name": integration.name,
                "category": integration.category,
                "purpose": integration.purpose,
                "needs": integration.needs,
                "state": result.state,
                "label": STATE_LABELS[result.state],
                "chip_tone": STATE_CHIP_TONES[result.state],
                "icon": integration.icon,
                "icon_style": ICON_STYLES.get(tone, ICON_STYLES["slate"]),
                "detail": result.detail,
                "action": integration.action,
            }
        )
    return tiles


def _groups(tiles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group tiles by the design's category order."""
    groups: list[dict[str, Any]] = []
    for category in integrations.CATEGORIES:
        members = [tile for tile in tiles if tile["category"] == category]
        if members:
            groups.append({"category": category, "tiles": members})
    return groups


def _context(
    results: Mapping[str, CheckResult], **extra: Any
) -> dict[str, Any]:
    tiles = _tiles(results)
    context: dict[str, Any] = {
        "groups": _groups(tiles),
        "tiles": tiles,
        "summary": integrations.summarize(results),
        "broken_tiles": [tile for tile in tiles if tile["state"] == "broken"],
        "active_nav": "settings.integrations",
        "crumbs": ["Settings", "Integrations"],
    }
    context.update(extra)
    return context


def _render(
    request: Request, results: Mapping[str, CheckResult], **extra: Any
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "settings/integrations.html",
        _context(results, **extra),
    )


@router.get("/settings/integrations", response_class=HTMLResponse)
def integrations_screen(request: Request) -> HTMLResponse:
    """Render the tile grid, reusing the last pass when it is fresh."""
    results: Optional[dict[str, CheckResult]] = integrations.cached_results()
    if results is None:
        results = integrations.run_all()
        integrations.remember(results)
    return _render(request, results)


@router.post("/settings/integrations/test-all", response_class=HTMLResponse)
def test_all(request: Request) -> HTMLResponse:
    """Run every check, write one runs row, and return the updated grid."""
    started = time.perf_counter()
    results = integrations.run_all()
    elapsed = time.perf_counter() - started
    integrations.remember(results)
    recorded = integrations.record_test_all(results)
    return _render(
        request,
        results,
        tested=f"Tested {len(results)} integrations in {elapsed:.2f}s.",
        recorded=recorded,
        test_all=True,
    )


@router.post("/settings/integrations/{key}/test", response_class=HTMLResponse)
def test_one(request: Request, key: str) -> Response:
    """Run one integration's check and return the updated grid."""
    integration = integrations.get(key)
    if integration is None:
        raise HTTPException(status_code=404, detail="Unknown integration")

    cached = integrations.cached_results()
    results = dict(cached) if cached is not None else integrations.run_all()
    result = integrations.run_check(integration)
    results[key] = result
    integrations.remember(results)
    return _render(
        request,
        results,
        checked={
            "name": integration.name,
            "state": result.state,
            "label": STATE_LABELS[result.state],
            "detail": result.detail,
        },
    )
