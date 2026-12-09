"""The console application.

Run it with::

    uvicorn app.main:app --host 127.0.0.1 --port 8100

No startup hook touches MongoDB: importing ``sgc`` is deliberately avoided here
so the shell comes up on a machine with no database.
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.middleware import HostGuardMiddleware
from app.routes import (
    assistant,
    audience,
    campaigns,
    channels,
    communities,
    data,
    grants,
    home,
    integrations,
    nonprofits,
    pipeline,
    report,
    settings,
    sponsors,
    templates as template_routes,
    volunteers,
)
from app.settings import load_settings
from app.templating import templates
from sgc.facts import FactsError


def create_app() -> FastAPI:
    """Build one console application instance."""
    app_settings = load_settings()
    application = FastAPI(
        title="Seattle GiveCamp Console",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    application.add_middleware(HostGuardMiddleware)
    application.mount(
        "/static",
        StaticFiles(directory=str(app_settings.static_dir)),
        name="static",
    )
    application.include_router(home.router)
    application.include_router(assistant.router)
    application.include_router(data.router)
    application.include_router(integrations.router)
    application.include_router(settings.router)
    application.include_router(volunteers.router)
    application.include_router(report.router)
    application.include_router(channels.router)
    application.include_router(communities.router)
    application.include_router(campaigns.router)
    application.include_router(pipeline.router)
    application.include_router(audience.router)
    application.include_router(template_routes.router)
    application.include_router(nonprofits.router)
    application.include_router(grants.router)
    application.include_router(sponsors.router)

    @application.exception_handler(FactsError)
    async def facts_error_handler(
        request: Request, exc: FactsError
    ) -> Response:
        """Show a malformed facts file as a styled page, never a traceback."""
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

    @application.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ) -> Response:
        """Keep HTTP errors inside the console shell instead of a JSON trace."""
        if exc.status_code == 404:
            return templates.TemplateResponse(
                request,
                "errors/404.html",
                {"crumbs": ["Not found"], "active_nav": ""},
                status_code=404,
            )
        return PlainTextResponse(str(exc.detail), status_code=exc.status_code)

    return application


app = create_app()
