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
from app.routes import home, volunteers
from app.settings import load_settings
from app.templating import templates


def create_app() -> FastAPI:
    """Build one console application instance."""
    settings = load_settings()
    application = FastAPI(
        title="Seattle GiveCamp Console",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    application.add_middleware(HostGuardMiddleware)
    application.mount(
        "/static",
        StaticFiles(directory=str(settings.static_dir)),
        name="static",
    )
    application.include_router(home.router)
    application.include_router(volunteers.router)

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
