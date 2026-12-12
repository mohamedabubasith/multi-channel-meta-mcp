"""`mcmeta auth add`: sign in with Facebook in the browser and save one Page (and its Instagram account).

Flow: Facebook Login on a localhost callback -> short-lived user token -> long-lived user token -> the Page's
token from /me/accounts. A Page token taken from a long-lived user token does not expire; it stops working only if
the person changes their password, loses their role on the Page, or removes the app.
"""

from __future__ import annotations

import json
import secrets
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from ..config import GRAPH_VERSION, ig_app, meta_app
from ..errors import AccountError, from_graph_error
from .store import Account, add_account, validate_alias

SCOPES = (
    "pages_show_list",
    "pages_read_engagement",
    "pages_manage_posts",
    "business_management",
    "instagram_basic",
    "instagram_content_publish",
)
DEFAULT_PORT = 8766
LOGIN_TIMEOUT = 300


def _graph(path: str, **params) -> dict:
    r = httpx.get(f"https://graph.facebook.com/{GRAPH_VERSION}/{path}", params=params, timeout=30)
    body = r.json() if r.headers.get("content-type", "").startswith(("application/json", "text/javascript")) else {}
    if r.status_code >= 400 or "error" in body:
        raise from_graph_error(body or {"error": {"message": r.text[:300]}}, r.status_code)
    return body


def _wait_for_code(port: int, state: str, url: str, open_browser: bool) -> str:
    got: dict[str, str] = {}

    class Callback(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            u = urlparse(self.path)
            if u.path != "/callback":
                self.send_response(404)
                self.end_headers()
                return
            got.update({k: v[0] for k, v in parse_qs(u.query).items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<p>Signed in. You can close this tab and go back to the terminal.</p>")

        def log_message(self, *_: object) -> None:
            pass

    srv = HTTPServer(("localhost", port), Callback)
    srv.timeout = 5
    print(f"Open this link to sign in with Facebook:\n\n  {url}\n")
    if open_browser:
        webbrowser.open(url)
    deadline = time.monotonic() + LOGIN_TIMEOUT
    with srv:
        while not got and time.monotonic() < deadline:
            srv.handle_request()
    if not got:
        raise AccountError("No sign-in within 5 minutes. Run the command again.")
    if got.get("state") != state:
        raise AccountError("The sign-in reply did not match this request (state). Run the command again.")
    if "error" in got:
        raise AccountError(f"Facebook sign-in was cancelled or refused: {got.get('error_description', got['error'])}")
    return got["code"]


def _choose(pages: list[dict], page: str) -> dict:
    if not pages:
        raise AccountError(
            "This Facebook account manages no Pages that the app was allowed to see. Sign in again and tick the "
            "Page on the 'choose Pages' screen."
        )
    if page:
        for p in pages:
            if page in (p["id"], p.get("name")):
                return p
        raise AccountError(f"No Page '{page}' in this login. Pages: {', '.join(p['name'] for p in pages)}.")
    if len(pages) == 1:
        return pages[0]
    for i, p in enumerate(pages, 1):
        ig = p.get("instagram_business_account", {}).get("username", "")
        print(f"  {i}. {p['name']} ({p['id']})" + (f"  + Instagram @{ig}" if ig else ""))
    n = input("Which Page? Number: ").strip()
    if not n.isdigit() or not 1 <= int(n) <= len(pages):
        raise AccountError("Not a number from the list.")
    return pages[int(n) - 1]


def app_config() -> tuple[str, str, str]:
    app_id, secret, config_id = meta_app()
    if not (app_id and secret):
        raise AccountError(
            "No Meta app set up. Create one (see docs/SETUP_META.md), then save its id and secret as app.json in "
            "the config folder (`mcmeta doctor` shows where), or set MCMETA_APP_ID and MCMETA_APP_SECRET."
        )
    return app_id, secret, config_id


def dialog_url(redirect: str, state: str) -> str:
    app_id, _, config_id = app_config()
    q = {"client_id": app_id, "redirect_uri": redirect, "state": state, "response_type": "code"}
    q.update({"config_id": config_id} if config_id else {"scope": ",".join(SCOPES)})
    return f"https://www.facebook.com/{GRAPH_VERSION}/dialog/oauth?{urlencode(q)}"


def exchange(code: str, redirect: str) -> tuple[list[dict], list[str]]:
    """Code -> long-lived user token -> (the Pages it manages with their tokens, the granted permissions)."""
    app_id, secret, _ = app_config()
    short = _graph("oauth/access_token", client_id=app_id, client_secret=secret, redirect_uri=redirect, code=code)
    user = _graph(
        "oauth/access_token",
        grant_type="fb_exchange_token",
        client_id=app_id,
        client_secret=secret,
        fb_exchange_token=short["access_token"],
    )["access_token"]
    pages = _graph(
        "me/accounts",
        fields="id,name,access_token,instagram_business_account{id,username}",
        limit=100,
        access_token=user,
    ).get("data", [])
    perms = _graph("me/permissions", access_token=user).get("data", [])
    return pages, [x["permission"] for x in perms if x["status"] == "granted"]


def save(alias: str, page: dict, granted: list[str]) -> Account:
    ig = page.get("instagram_business_account") or {}
    acc = Account(
        alias=validate_alias(alias),
        page_id=page["id"],
        page_name=page.get("name", ""),
        ig_user_id=ig.get("id", ""),
        ig_username=ig.get("username", ""),
        scopes=granted,
    )
    add_account(acc, json.dumps({"page_token": page["access_token"]}))
    return acc


def sign_in(alias: str, *, page: str = "", port: int = DEFAULT_PORT, open_browser: bool = True) -> Account:
    alias = validate_alias(alias)
    state, redirect = secrets.token_urlsafe(16), f"http://localhost:{port}/callback"
    code = _wait_for_code(port, state, dialog_url(redirect, state), open_browser)
    pages, granted = exchange(code, redirect)
    return save(alias, _choose(pages, page), granted)


# --- Instagram login (MCMETA_LOGIN=instagram): no Facebook Page needed ------------------------------------------

IG_SCOPES = (
    "instagram_business_basic",
    "instagram_business_content_publish",
    "instagram_business_manage_comments",
    "instagram_business_manage_insights",
)


def ig_config() -> tuple[str, str]:
    app_id, secret = ig_app()
    if not (app_id and secret):
        raise AccountError(
            "No Instagram app set up. In your Meta app open Use cases > Instagram > API setup with Instagram login, "
            "copy the Instagram app ID and secret into MCMETA_IG_APP_ID and MCMETA_IG_APP_SECRET."
        )
    return app_id, secret


def ig_dialog_url(redirect: str, state: str) -> str:
    app_id, _ = ig_config()
    q = {
        "client_id": app_id,
        "redirect_uri": redirect,
        "response_type": "code",
        "scope": ",".join(IG_SCOPES),
        "state": state,
        "force_reauth": "true",
    }
    return f"https://www.instagram.com/oauth/authorize?{urlencode(q)}"


def ig_exchange(code: str, redirect: str) -> tuple[dict, str]:
    """Code -> 60-day token -> ({user_id, username}, token json to save)."""
    app_id, secret = ig_config()
    form = {
        "client_id": app_id,
        "client_secret": secret,
        "grant_type": "authorization_code",
        "redirect_uri": redirect,
        "code": code.removesuffix("#_"),
    }
    r = httpx.post("https://api.instagram.com/oauth/access_token", data=form, timeout=30)
    body = r.json()
    if r.status_code >= 400 or "error_message" in body or "error" in body:
        msg = body.get("error_message") or body.get("error", {}).get("message", r.text[:300])
        raise AccountError(f"Instagram sign-in failed: {msg}")
    short = (body.get("data") or [body])[0]["access_token"]
    r = httpx.get(
        "https://graph.instagram.com/access_token",
        params={"grant_type": "ig_exchange_token", "client_secret": secret, "access_token": short},
        timeout=30,
    )
    body = r.json()
    if r.status_code >= 400 or "error" in body:
        raise from_graph_error(body, r.status_code)
    token, now = body["access_token"], time.time()
    me = httpx.get(
        f"https://graph.instagram.com/{GRAPH_VERSION}/me",
        params={"fields": "user_id,username"},
        headers={"Authorization": f"Bearer {token}"},
        timeout=30,
    ).json()
    if "error" in me:
        raise from_graph_error(me, 400)
    tok = {"ig_token": token, "issued_at": now, "expires_at": now + int(body.get("expires_in", 5184000))}
    return {"user_id": str(me.get("user_id") or me["id"]), "username": me.get("username", "")}, json.dumps(tok)


def ig_save(alias: str, profile: dict, token_json: str) -> Account:
    acc = Account(
        alias=validate_alias(alias),
        ig_user_id=profile["user_id"],
        ig_username=profile["username"],
        scopes=list(IG_SCOPES),
        login="instagram",
    )
    add_account(acc, token_json)
    return acc
