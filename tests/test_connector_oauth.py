"""OAuth login for remote connectors: register, approve with the password, exchange, call, refresh, revoke."""

from __future__ import annotations

import base64
import hashlib
import secrets
from urllib.parse import parse_qs, urlparse

import pytest
from starlette.testclient import TestClient

from mcmeta.server import build_server
from mcmeta.web import serve as http

URL = "https://mcp.example.test"
TOKEN = "s" * 40
CB = "https://claude.ai/api/mcp/auth_callback"
META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientCapabilities": {}}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("MCMETA_PUBLIC_URL", URL)
    monkeypatch.setenv("MCMETA_HTTP_TOKEN", TOKEN)
    monkeypatch.setenv("MCMETA_OAUTH_PASSWORD", "correct horse battery")
    provider = http.oauth_provider()
    server = build_server(auth_server_provider=provider, auth=provider.settings)
    app = http.build_app(server, host="0.0.0.0", token=TOKEN, public_url="", provider=provider)  # noqa: S104
    with TestClient(app, base_url=URL) as c:
        yield c


def _tools(c, token):
    return c.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": META}},
        headers={
            "Authorization": f"Bearer {token}",
            "Mcp-Method": "tools/list",
            "Accept": "application/json, text/event-stream",
        },
    )


def test_full_connector_login(client):
    c = client
    assert _tools(c, "nope").status_code == 401
    assert "resource_metadata" in _tools(c, "nope").headers["www-authenticate"]
    assert c.get("/.well-known/oauth-protected-resource/mcp").json()["authorization_servers"]
    assert c.get("/healthz").status_code == 200

    bad = c.post("/register", json={"redirect_uris": ["https://evil.test/cb"], "client_name": "x"})
    assert bad.status_code == 400
    reg = c.post("/register", json={"redirect_uris": [CB], "client_name": "Claude"}).json()

    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    r = c.get(
        "/authorize",
        params={
            "response_type": "code",
            "client_id": reg["client_id"],
            "client_secret": reg["client_secret"],
            "redirect_uri": CB,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "st",
        },
        follow_redirects=False,
    )
    login = urlparse(r.headers["location"])
    req = parse_qs(login.query)["req"][0]
    page = c.get(f"/login?req={req}")
    assert "Claude" in page.text and page.headers["x-frame-options"] == "DENY"

    assert "Wrong password" in c.post("/login", data={"req": req, "password": "guess"}).text
    ok = c.post("/login", data={"req": req, "password": "correct horse battery"}, follow_redirects=False)
    back = urlparse(ok.headers["location"])
    assert f"{back.scheme}://{back.netloc}{back.path}" == CB
    q = parse_qs(back.query)
    assert q["state"] == ["st"]
    assert c.post("/login", data={"req": req, "password": "correct horse battery"}).status_code == 400  # used

    tok = c.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": q["code"][0],
            "redirect_uri": CB,
            "client_id": reg["client_id"],
            "client_secret": reg["client_secret"],
            "code_verifier": verifier,
        },
    ).json()
    assert _tools(c, tok["access_token"]).status_code == 200
    again = c.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": q["code"][0],
            "redirect_uri": CB,
            "client_id": reg["client_id"],
            "client_secret": reg["client_secret"],
            "code_verifier": verifier,
        },
    )
    assert again.status_code == 400  # a code works once

    new = c.post(
        "/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tok["refresh_token"],
            "client_id": reg["client_id"],
            "client_secret": reg["client_secret"],
        },
    ).json()
    assert _tools(c, new["access_token"]).status_code == 200
    old = c.post(
        "/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tok["refresh_token"],
            "client_id": reg["client_id"],
            "client_secret": reg["client_secret"],
        },
    )
    assert old.status_code == 400  # refresh tokens rotate

    rv = c.post(
        "/revoke",
        data={"token": new["access_token"], "client_id": reg["client_id"], "client_secret": reg["client_secret"]},
    )
    assert rv.status_code == 200, rv.text
    assert _tools(c, new["access_token"]).status_code == 401
    assert _tools(c, TOKEN).status_code == 200  # the static token still works for n8n / CLI clients


def test_redirect_rules(monkeypatch):
    from mcmeta.web.oauth import redirect_allowed

    assert redirect_allowed(CB) and redirect_allowed("http://127.0.0.1:33418/callback")
    assert not redirect_allowed("https://claude.ai.evil.test/api/mcp/auth_callback")
    assert not redirect_allowed("http://example.com/cb")
    monkeypatch.setenv("MCMETA_OAUTH_REDIRECTS", "https://chatgpt.com/connector_platform_oauth_redirect")
    assert redirect_allowed("https://chatgpt.com/connector_platform_oauth_redirect")
