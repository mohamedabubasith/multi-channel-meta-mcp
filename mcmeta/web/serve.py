"""HTTP mode: MCP over Streamable HTTP (stateless, JSON responses) and/or the REST API, chosen with MCMETA_SERVE,
protected by a bearer token."""

from __future__ import annotations

import hmac
import ipaddress
import logging
import os

from fastapi import FastAPI
from mcp.server.mcpserver import MCPServer
from starlette.responses import JSONResponse

from .api.app import create_api

log = logging.getLogger(__name__)
LOOPBACK = ("127.0.0.1", "localhost", "::1")
MODES = ("mcp", "api", "both")


def _loopback(host: str) -> bool:
    try:
        return host in LOOPBACK or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class BearerAuth:
    """ASGI wrapper for the MCP app when there is no OAuth: every request needs `Authorization: Bearer <token>`."""

    def __init__(self, app, token: str) -> None:
        self.app, self.expected = app, f"Bearer {token}".encode()

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http":
            got = dict(scope.get("headers") or []).get(b"authorization", b"")
            if not hmac.compare_digest(got, self.expected):
                await JSONResponse(
                    {"error": "missing or wrong bearer token"}, status_code=401, headers={"WWW-Authenticate": "Bearer"}
                )(scope, receive, send)
                return
        await self.app(scope, receive, send)


def serve_mode() -> str:
    """MCMETA_SERVE: `mcp` (default) serves /mcp for AI clients, `api` the REST API, `both` serves both."""
    mode = os.environ.get("MCMETA_SERVE", "mcp").strip().lower()
    if mode not in MODES:
        raise SystemExit(f"MCMETA_SERVE must be one of {', '.join(MODES)}; got '{mode}'.")
    return mode


def build_app(server: MCPServer, *, host: str, token: str, public_url: str, provider=None, mode: str = "mcp"):
    """One ASGI app: FastAPI at the root (/healthz, and the REST API when enabled), with the MCP app
    (/mcp, and the claude.ai login when OAuth is on) mounted underneath when enabled."""
    if mode in ("api", "both"):
        app = create_api(server, token=token, provider=provider, public_url=public_url)
    else:
        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict:
        return {"ok": True, "serve": mode}

    if public_url.startswith("https://") and token:  # sign in Pages on the server itself
        from .meta_login import register as register_meta_login

        register_meta_login(app, public_url, os.environ.get("MCMETA_OAUTH_PASSWORD") or token)

    if mode in ("mcp", "both"):
        if provider:  # the SDK checks tokens on /mcp (OAuth or the static token); /login approves new connectors
            from .oauth import register_routes

            register_routes(server, provider)
        mcp_app = server.streamable_http_app(stateless_http=True, json_response=True, host=host)
        app.router.lifespan_context = lambda _: mcp_app.router.lifespan_context(mcp_app)
        app.mount("/", BearerAuth(mcp_app, token) if token and not provider else mcp_app)
    return app


def oauth_provider():
    """OAuth login for claude.ai-style connectors: on when MCMETA_PUBLIC_URL (https) and MCMETA_HTTP_TOKEN are set.
    The login password is MCMETA_OAUTH_PASSWORD, or the HTTP token when that is unset."""
    url, token = os.environ.get("MCMETA_PUBLIC_URL", ""), os.environ.get("MCMETA_HTTP_TOKEN", "")
    if not (url.startswith("https://") and token) or os.environ.get("MCMETA_OAUTH", "1") == "0":
        return None
    password = os.environ.get("MCMETA_OAUTH_PASSWORD") or token
    if len(password) < 12:
        raise SystemExit("MCMETA_OAUTH_PASSWORD is too short: use at least 12 characters.")
    from .oauth import Provider

    return Provider(url, password, token)


def serve(server: MCPServer, host: str, port: int, provider=None) -> None:
    import uvicorn

    logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines print full URLs, secrets included

    token = os.environ.get("MCMETA_HTTP_TOKEN", "")
    if not token and not _loopback(host):
        raise SystemExit(
            f"Refusing to listen on {host} without a token: set MCMETA_HTTP_TOKEN (e.g. `openssl rand -hex 32`)."
        )
    if token and len(token) < 24:
        raise SystemExit("MCMETA_HTTP_TOKEN is too short: use at least 24 random characters.")
    public_url = os.environ.get("MCMETA_PUBLIC_URL", "")
    mode = serve_mode()
    app = build_app(server, host=host, token=token, public_url=public_url, provider=provider, mode=mode)
    log.info("serving: %s", mode)
    uvicorn.run(app, host=host, port=port, log_level="info")
