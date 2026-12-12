"""MCMETA_LOGIN=instagram: Instagram's own login, graph.instagram.com, token renewal, no Facebook tools."""

import json
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError
from starlette.testclient import TestClient

from mcmeta.auth import login
from mcmeta.auth.store import Account, add_account, load_accounts, load_token
from mcmeta.config import Settings
from mcmeta.graph import Graph
from mcmeta.server import build_server, selected
from mcmeta.tools import facebook, instagram
from mcmeta.web import serve

URL, TOKEN = "https://meta.example.test", "t" * 32


@pytest.fixture
def ig_mode(monkeypatch):
    monkeypatch.setenv("MCMETA_LOGIN", "instagram")
    monkeypatch.setenv("MCMETA_IG_APP_ID", "777")
    monkeypatch.setenv("MCMETA_IG_APP_SECRET", "igsec")


def _ig_account(expires_in: float, issued_ago: float = 0) -> None:
    now = time.time()
    tok = {"ig_token": "IGT", "issued_at": now - issued_ago, "expires_at": now + expires_in}
    add_account(Account(alias="ig", ig_user_id="555", ig_username="me", login="instagram"), json.dumps(tok))


def test_web_sign_in_goes_to_instagram(ig_mode, monkeypatch):
    monkeypatch.setattr(
        login, "ig_exchange", lambda code, redirect: ({"user_id": "555", "username": "me"}, '{"ig_token": "x"}')
    )
    app = serve.build_app(
        build_server(Settings()), host="0.0.0.0", token=TOKEN, public_url=URL, mode="api"
    )  # noqa: S104
    with TestClient(app, base_url=URL) as c:
        assert "Continue to Instagram" in c.get("/auth/meta").text
        r = c.post("/auth/meta", data={"alias": "ig", "password": TOKEN}, follow_redirects=False)
        u = urlparse(r.headers["location"])
        q = parse_qs(u.query)
        assert u.netloc == "www.instagram.com" and q["client_id"] == ["777"]
        assert "instagram_business_content_publish" in q["scope"][0]
        r = c.get(f"/auth/meta/callback?code=abc&state={q['state'][0]}")
        assert "@me" in r.text
    acc = load_accounts()["ig"]
    assert (acc.login, acc.page_id, acc.ig_user_id) == ("instagram", "", "555")


def test_facebook_tools_hidden(ig_mode):
    names = {s.name for s in selected(Settings())}
    assert "ig_publish" in names and not any(n.startswith("fb_") for n in names)


@pytest.mark.anyio
async def test_calls_go_to_graph_instagram(meta):
    _ig_account(expires_in=40 * 86400)
    meta("GET", "555/content_publishing_limit", {"data": [{"quota_usage": 1}]})
    await instagram.ig_publishing_limit("ig")
    assert meta.calls[0]["host"] == "graph.instagram.com"
    with pytest.raises(ToolError, match="Instagram-only"):
        await facebook.fb_posts_list("ig")


@pytest.mark.anyio
async def test_token_renewed_when_close_to_expiry(meta):
    _ig_account(expires_in=5 * 86400, issued_ago=55 * 86400)
    seen = []

    def refresh(req):
        seen.append(req.url.path)
        return httpx.Response(200, json={"access_token": "NEW", "expires_in": 5184000})

    Graph.sync_transport = httpx.MockTransport(refresh)
    meta("GET", "555/content_publishing_limit", {"data": [{"quota_usage": 1}]})
    await instagram.ig_publishing_limit("ig")
    assert seen == ["/refresh_access_token"] and json.loads(load_token("ig"))["ig_token"] == "NEW"
    assert meta.calls[0]["headers"]["authorization"] == "Bearer NEW"


@pytest.mark.anyio
async def test_expired_token_asks_to_sign_in_again(meta):
    _ig_account(expires_in=-10)
    with pytest.raises(ToolError, match="expired"):
        await instagram.ig_publishing_limit("ig")
