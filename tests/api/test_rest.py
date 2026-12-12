"""REST API: token, envelope, problem+json errors, multipart upload, serve modes."""

import pytest
from starlette.testclient import TestClient

from mcmeta.config import Settings
from mcmeta.server import build_server
from mcmeta.web import serve
from tests.conftest import IG, PAGE

TOKEN = "t" * 32
H = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def api():
    app = serve.build_app(build_server(Settings()), host="127.0.0.1", token=TOKEN, public_url="", mode="both")
    with TestClient(app) as c:
        yield c


def test_accounts_envelope_and_token(api, account):
    assert api.get("/api/accounts").status_code == 401
    r = api.get("/api/accounts", headers=H)
    assert r.status_code == 200
    body = r.json()
    assert body["data"]["accounts"][0]["instagram_username"] == "testig"
    assert body["meta"]["tool"] == "meta_accounts_list" and body["meta"]["request_id"].startswith("r_")


def test_errors_are_problem_json(api, account, meta):
    r = api.get("/api/accounts/nope/instagram/limit", headers=H)
    assert r.status_code == 403 and r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["code"] == "account_login"
    meta("GET", "content_publishing_limit", {"error": {"code": 4, "message": "too many calls"}}, status=400)
    r = api.get("/api/accounts/main/instagram/limit", headers=H)
    assert (r.status_code, r.json()["code"]) == (429, "rate_limited")
    meta("POST", f"{IG}/media", {"error": {"code": 100, "message": "bad param"}}, status=400)
    r = api.post("/api/accounts/main/instagram", headers=H, json={"kind": "photo", "image_url": "https://e.com/a.jpg"})
    assert (r.status_code, r.json()["code"]) == (400, "meta_rejected")
    r = api.post("/api/accounts/main/instagram", headers=H, json={"kind": "gif"})
    assert (r.status_code, r.json()["code"]) == (422, "validation_failed")
    assert api.get("/api/nothing", headers=H).json()["code"] == "not_found"


def test_multipart_reel_to_facebook(api, account, meta, tmp_path):
    meta(
        "POST", f"{PAGE}/video_reels", {"video_id": "V1", "upload_url": "https://rupload.facebook.com/x/V1"}, {"ok": 1}
    )
    meta("POST", "/x/V1", {"success": True})
    r = api.post(
        "/api/accounts/main/facebook/file",
        headers=H,
        data={"kind": "reel", "message": "hi"},
        files={"file": ("clip.mp4", b"\x00\x00\x00\x18ftypmp42" + b"x" * 100, "video/mp4")},
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["status"] == "processing"
    assert not any((tmp_path / "data" / "incoming").iterdir())  # the upload was deleted after the call


def test_serve_modes(account):
    for mode, api_code, mcp_code in (("mcp", 404, 400), ("api", 200, 404)):
        app = serve.build_app(build_server(Settings()), host="127.0.0.1", token=TOKEN, public_url="", mode=mode)
        with TestClient(app, base_url="http://127.0.0.1:8765") as c:
            assert c.get("/healthz").json() == {"ok": True, "serve": mode}
            assert c.get("/api/accounts", headers=H).status_code == api_code
            assert c.post("/mcp", json={}, headers=H).status_code == mcp_code
