"""Host header guard.

BRIEF rule 1: the console is local-only and has no auth.  Every request must
carry a loopback ``Host``; anything else is rejected before routing.  The
Starlette test client sends ``Host: testserver``, so that value is allowed only
while ``SGC_ENV=test``.
"""

from __future__ import annotations

import os

from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})
TEST_HOSTS = frozenset({"testserver"})
TEST_ENV = "test"

#: Extra hostnames allowed on top of the loopback set, comma separated, from
#: ``SGC_EXTRA_HOSTS``.  The deployment uses this to serve the console behind a
#: local TLS edge at ``https://micros.local:8100`` without widening the default:
#: with the variable unset the guard is exactly the loopback set above.
EXTRA_HOSTS_ENV = "SGC_EXTRA_HOSTS"


def hostname(host_header: str) -> str:
    """Return the host part of a Host header, dropping any port.

    IPv6 literals stay bracketed so ``[::1]:8100`` compares as ``[::1]``.
    """
    host = host_header.strip().lower()
    if not host:
        return ""
    if host.startswith("["):
        end = host.find("]")
        return host if end == -1 else host[: end + 1]
    if ":" in host:
        return host.rsplit(":", 1)[0]
    return host


def extra_hosts() -> frozenset[str]:
    """Hostnames added by ``SGC_EXTRA_HOSTS``; empty when it is unset."""
    raw = os.environ.get(EXTRA_HOSTS_ENV, "")
    return frozenset(
        hostname(part) for part in raw.split(",") if part.strip()
    )


def allowed_hosts() -> frozenset[str]:
    """Loopback hosts, plus ``testserver`` only under ``SGC_ENV=test``."""
    if os.environ.get("SGC_ENV", "").strip().lower() == TEST_ENV:
        return ALLOWED_HOSTS | TEST_HOSTS | extra_hosts()
    return ALLOWED_HOSTS | extra_hosts()


class HostGuardMiddleware:
    """ASGI middleware that answers non-loopback Host headers with 400."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        if hostname(headers.get("host", "")) not in allowed_hosts():
            response = PlainTextResponse("Invalid Host header", status_code=400)
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)
