"""OAuth login for remote connectors (claude.ai, Claude Desktop, ChatGPT-style clients) in HTTP mode.

The server is its own small OAuth 2.1 authorization server, built on the MCP SDK's auth routes: clients register
themselves (dynamic client registration), the owner approves on /login by typing the server password, and the
client gets an access token plus a refresh token. The static MCMETA_HTTP_TOKEN keeps working for n8n, CI and CLI
clients. Tokens are stored hashed in the state database, so they survive restarts.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import html
import json
import os
import secrets
import time
from urllib.parse import urlparse

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    RefreshToken,
    RegistrationError,
    construct_redirect_uri,
)
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from ..safety.state import db

CLAUDE_CALLBACKS = ("https://claude.ai/api/mcp/auth_callback", "https://claude.com/api/mcp/auth_callback")
ACCESS_TTL = 24 * 3600
REFRESH_TTL = 90 * 24 * 3600
CODE_TTL = 300
PENDING_TTL = 600

SCHEMA = """CREATE TABLE IF NOT EXISTS oauth (
    kind TEXT NOT NULL,       -- client | pending | code | access | refresh
    key TEXT NOT NULL,        -- client id, request id, or sha256 of the code/token
    data TEXT NOT NULL,       -- JSON
    expires REAL NOT NULL DEFAULT 0,  -- unix time, 0 = never
    PRIMARY KEY (kind, key)
)"""


def _h(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _put(kind: str, key: str, data: dict, ttl: float = 0) -> None:
    db().execute(
        "INSERT OR REPLACE INTO oauth VALUES (?,?,?,?)", (kind, key, json.dumps(data), time.time() + ttl if ttl else 0)
    )


def _get(kind: str, key: str) -> dict | None:
    row = db().execute("SELECT data, expires FROM oauth WHERE kind=? AND key=?", (kind, key)).fetchone()
    if not row or (row[1] and row[1] < time.time()):
        return None
    return json.loads(row[0])


def _del(kind: str, key: str) -> None:
    db().execute("DELETE FROM oauth WHERE kind=? AND key=?", (kind, key))


def redirect_allowed(uri: str) -> bool:
    """claude.ai callbacks, loopback (Claude Code, desktop apps), plus prefixes in MCMETA_OAUTH_REDIRECTS."""
    if uri in CLAUDE_CALLBACKS:
        return True
    u = urlparse(uri)
    if u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost", "::1"):
        return True
    extra = [p.strip() for p in os.environ.get("MCMETA_OAUTH_REDIRECTS", "").split(",") if p.strip()]
    return any(uri.startswith(p) for p in extra if p.startswith("https://"))


class Provider:
    def __init__(self, public_url: str, password: str, static_token: str) -> None:
        self.base = public_url.rstrip("/")
        self.password, self.static_token = password, static_token
        self.settings = auth_settings(public_url)
        db().execute(SCHEMA)

    # clients (dynamic registration)
    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        d = _get("client", client_id)
        return OAuthClientInformationFull.model_validate(d) if d else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        bad = [str(u) for u in client_info.redirect_uris or [] if not redirect_allowed(str(u))]
        if bad or not client_info.redirect_uris:
            raise RegistrationError("invalid_redirect_uri", f"redirect URI not allowed: {', '.join(bad) or 'none'}")
        _put("client", client_info.client_id or "", client_info.model_dump(mode="json"))

    # authorize: park the request, send the owner to /login
    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        req = secrets.token_urlsafe(24)
        _put("pending", req, {"client_id": client.client_id, "params": params.model_dump(mode="json")}, PENDING_TTL)
        return f"{self.base}/login?req={req}"

    def approve(self, req: str) -> str | None:
        """Owner typed the right password: turn the parked request into a code; return the client redirect."""
        p = _get("pending", req)
        if not p:
            return None
        _del("pending", req)
        params = AuthorizationParams.model_validate(p["params"])
        code = secrets.token_urlsafe(32)
        ac = AuthorizationCode(
            code=code,
            scopes=params.scopes or [],
            expires_at=time.time() + CODE_TTL,
            client_id=p["client_id"],
            code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=params.resource,
            subject="owner",
        )
        _put("code", _h(code), ac.model_dump(mode="json"), CODE_TTL)
        return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)

    async def load_authorization_code(self, client: OAuthClientInformationFull, authorization_code: str):
        d = _get("code", _h(authorization_code))
        return AuthorizationCode.model_validate(d) if d and d["client_id"] == client.client_id else None

    async def exchange_authorization_code(self, client: OAuthClientInformationFull, authorization_code) -> OAuthToken:
        _del("code", _h(authorization_code.code))  # one use only
        return self._issue(client.client_id or "", authorization_code.scopes, authorization_code.resource)

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str):
        d = _get("refresh", _h(refresh_token))
        return (
            RefreshToken.model_validate({**d, "token": refresh_token})
            if d and d["client_id"] == client.client_id
            else None
        )

    async def exchange_refresh_token(self, client: OAuthClientInformationFull, refresh_token, scopes) -> OAuthToken:
        _del("refresh", _h(refresh_token.token))  # rotate
        return self._issue(client.client_id or "", scopes or refresh_token.scopes, refresh_token.resource)

    def _issue(self, client_id: str, scopes: list[str], resource: str | None) -> OAuthToken:
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        now = int(time.time())
        _put(
            "access",
            _h(access),
            AccessToken(
                token="",
                client_id=client_id,
                scopes=scopes,
                resource=resource,
                expires_at=now + ACCESS_TTL,
                subject="owner",
            ).model_dump(mode="json"),
            ACCESS_TTL,
        )
        _put(
            "refresh",
            _h(refresh),
            RefreshToken(
                token="",
                client_id=client_id,
                scopes=scopes,
                resource=resource,
                expires_at=now + REFRESH_TTL,
                subject="owner",
            ).model_dump(mode="json"),
            REFRESH_TTL,
        )
        return OAuthToken(
            access_token=access,
            token_type="Bearer",
            expires_in=ACCESS_TTL,
            refresh_token=refresh,
            scope=" ".join(scopes) or None,
        )

    async def load_access_token(self, token: str) -> AccessToken | None:
        if self.static_token and hmac.compare_digest(token.encode(), self.static_token.encode()):
            return AccessToken(token=token, client_id="static-token", scopes=[], subject="owner")
        d = _get("access", _h(token))
        return AccessToken.model_validate({**d, "token": token}) if d else None

    async def revoke_token(self, token) -> None:
        if token.client_id == "static-token":
            return
        for kind in ("access", "refresh"):
            _del(kind, _h(token.token))


def auth_settings(public_url: str) -> AuthSettings:
    base = public_url.rstrip("/")
    return AuthSettings(
        issuer_url=base,
        resource_server_url=f"{base}/mcp",
        validate_token_resource=False,
        client_registration_options=ClientRegistrationOptions(enabled=True),
        revocation_options=RevocationOptions(enabled=True),
    )


PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Approve access</title><style>body{{font:16px system-ui;max-width:420px;margin:12vh auto;padding:0 20px}}
input,button{{font:inherit;width:100%;padding:10px;margin:8px 0;box-sizing:border-box}}.e{{color:#b00}}</style></head>
<body><h2>Multi-channel Meta MCP</h2><p><b>{client}</b> wants to use your Facebook Pages and Instagram accounts through this server.</p>
<form method="post"><input type="hidden" name="req" value="{req}">
<input type="password" name="password" placeholder="Server password" autofocus required>
<button>Approve</button></form><p class="e">{error}</p></body></html>"""


def register_routes(server, provider: Provider) -> None:
    @server.custom_route("/login", ["GET", "POST"])
    async def login(request: Request) -> Response:
        if request.method == "GET":
            req = request.query_params.get("req", "")
            error = ""
        else:
            form = await request.form()
            req, pw = str(form.get("req", "")), str(form.get("password", ""))
            if hmac.compare_digest(pw.encode(), provider.password.encode()):
                target = provider.approve(req)
                if target:
                    return RedirectResponse(target, status_code=302)
                error = "This request expired. Start the connection again from your app."
            else:
                await asyncio.sleep(1)  # slows guessing; the password itself must be long
                error = "Wrong password."
        p = _get("pending", req)
        if not p:
            return HTMLResponse("<p>This request expired. Start the connection again from your app.</p>", 400)
        client = await provider.get_client(p["client_id"])
        name = (client.client_name if client else None) or "An app"
        return HTMLResponse(
            PAGE.format(client=html.escape(name), req=html.escape(req), error=error),
            headers={"X-Frame-Options": "DENY", "Cache-Control": "no-store"},
        )
