"""MCMETA_LOGIN=instagram: Meta's Unified login (no Facebook Page), shared Instagram accounts, no Facebook tools."""

import json
from urllib.parse import parse_qs, urlparse

import pytest
from mcp.server.mcpserver.exceptions import ToolError
from starlette.testclient import TestClient

from mcmeta.auth import login
from mcmeta.auth.store import Account, add_account, load_accounts, load_token
from mcmeta.config import Settings
from mcmeta.server import build_server, selected
from mcmeta.tools import facebook, instagram
from mcmeta.web import serve

URL, TOKEN = "https://meta.example.test", "t" * 32


@pytest.fixture
def ig_mode(monkeypatch):
    monkeypatch.setenv("MCMETA_LOGIN", "instagram")
    monkeypatch.setenv("MCMETA_APP_ID", "123")
    monkeypatch.setenv("MCMETA_APP_SECRET", "sec")
    monkeypatch.setenv("MCMETA_LOGIN_CONFIG_ID", "999")


def _client():
    app = serve.build_app(
        build_server(Settings()), host="0.0.0.0", token=TOKEN, public_url=URL, mode="api"
    )  # noqa: S104
    return TestClient(app, base_url=URL)


def _state(c):
    r = c.post("/auth/meta", data={"alias": "ig", "password": TOKEN}, follow_redirects=False)
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert q["config_id"] == ["999"] and "scope" not in q
    return q["state"][0]


def test_unified_login_saves_the_shared_account(ig_mode, monkeypatch):
    monkeypatch.setattr(login, "unified_exchange", lambda code, redirect: ([{"id": "555", "username": "me"}], "SUAT"))
    with _client() as c:
        assert "Unified login" in c.get("/auth/meta").text
        assert "@me" in c.get(f"/auth/meta/callback?code=abc&state={_state(c)}").text
    acc = load_accounts()["ig"]
    assert (acc.login, acc.page_id, acc.ig_user_id) == ("instagram", "", "555")
    assert json.loads(load_token("ig"))["page_token"] == "SUAT"


def test_several_accounts_pick_one_and_none_shared(ig_mode, monkeypatch):
    accts = [{"id": "1", "username": "a"}, {"id": "2", "username": "b"}]
    monkeypatch.setattr(login, "unified_exchange", lambda code, redirect: (accts, "SUAT"))
    with _client() as c:
        r = c.get(f"/auth/meta/callback?code=abc&state={_state(c)}")
        key = r.text.split('name=key value="')[1].split('"')[0]
        assert "@b" in c.post("/auth/meta/pick", data={"key": key, "page": "2"}).text
        monkeypatch.setattr(login, "unified_exchange", lambda code, redirect: ([], "SUAT"))
        assert "No Instagram account" in c.get(f"/auth/meta/callback?code=abc&state={_state(c)}").text
    assert load_accounts()["ig"].ig_username == "b"


def test_facebook_tools_hidden(ig_mode):
    names = {s.name for s in selected(Settings())}
    assert "ig_publish" in names and not any(n.startswith("fb_") for n in names)


@pytest.mark.anyio
async def test_instagram_only_account_tools(meta):
    add_account(Account(alias="ig", ig_user_id="555", login="instagram"), json.dumps({"page_token": "SUAT"}))
    meta("GET", "555/content_publishing_limit", {"data": [{"quota_usage": 1}]})
    await instagram.ig_publishing_limit("ig")
    assert meta.calls[0]["host"] == "graph.facebook.com"
    assert meta.calls[0]["headers"]["authorization"] == "Bearer SUAT"
    with pytest.raises(ToolError, match="Instagram-only"):
        await facebook.fb_posts_list("ig")
