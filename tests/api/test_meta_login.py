"""Server-side Page sign-in: password, Facebook redirect, callback saves the chosen Page."""

from urllib.parse import parse_qs, urlparse

import pytest
from starlette.testclient import TestClient

from mcmeta.auth import login
from mcmeta.auth.store import load_accounts, load_token
from mcmeta.config import Settings
from mcmeta.server import build_server
from mcmeta.web import serve

URL, TOKEN = "https://meta.example.test", "t" * 32
PAGES = [
    {"id": "11", "name": "One", "access_token": "PT1", "instagram_business_account": {"id": "91", "username": "one"}},
    {"id": "22", "name": "Two", "access_token": "PT2"},
]


@pytest.fixture
def c(monkeypatch):
    monkeypatch.setenv("MCMETA_APP_ID", "123")
    monkeypatch.setenv("MCMETA_APP_SECRET", "sec")
    app = serve.build_app(
        build_server(Settings()), host="0.0.0.0", token=TOKEN, public_url=URL, mode="api"
    )  # noqa: S104
    with TestClient(app, base_url=URL) as client:
        yield client


def _start(c, alias="main"):
    r = c.post("/auth/meta", data={"alias": alias, "password": TOKEN}, follow_redirects=False)
    assert r.status_code == 303
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert q["redirect_uri"] == [f"{URL}/auth/meta/callback"] and q["client_id"] == ["123"]
    return q["state"][0]


def test_wrong_password(c):
    assert "Wrong password" in c.post("/auth/meta", data={"alias": "main", "password": "nope"}).text


def test_one_page_is_saved(c, monkeypatch):
    monkeypatch.setattr(login, "exchange", lambda code, redirect: (PAGES[:1], ["instagram_basic"]))
    state = _start(c)
    r = c.get(f"/auth/meta/callback?code=abc&state={state}")
    assert "@one" in r.text
    assert load_accounts()["main"].ig_user_id == "91" and "PT1" in load_token("main")
    assert c.get(f"/auth/meta/callback?code=abc&state={state}").status_code == 400  # state used once


def test_several_pages_pick_one(c, monkeypatch):
    monkeypatch.setattr(login, "exchange", lambda code, redirect: (PAGES, []))
    r = c.get(f"/auth/meta/callback?code=abc&state={_start(c, 'food')}")
    key = r.text.split('name=key value="')[1].split('"')[0]
    r = c.post("/auth/meta/pick", data={"key": key, "page": "22"})
    assert "Two" in r.text and load_accounts()["food"].page_id == "22"
