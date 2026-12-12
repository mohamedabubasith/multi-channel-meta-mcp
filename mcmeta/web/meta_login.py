"""Sign in a Facebook Page / Instagram account from the browser, on the server itself (https redirect).

/auth/meta asks for an alias and the server password, sends the owner to Facebook, and the callback saves the
chosen Page's token on the server. Same result as `mcmeta auth add` on a computer, without moving logins around.
"""

from __future__ import annotations

import asyncio
import hmac
import secrets
import time
from html import escape

import anyio
from fastapi import FastAPI, Request
from starlette.responses import HTMLResponse, RedirectResponse

from ..auth import login
from ..auth.store import validate_alias
from ..config import login_mode

TTL = 600
# ponytail: in-memory pending logins, one server process; move to state.db if it ever runs several workers
_pending: dict[str, dict] = {}

STYLE = (
    "<style>body{font-family:system-ui,sans-serif;max-width:32rem;margin:4rem auto;padding:0 1rem;line-height:1.5}"
    "input,button{font:inherit;padding:.5rem;margin:.25rem 0;width:100%;box-sizing:border-box}"
    "button{cursor:pointer}</style>"
)


def _page(body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(f"<!doctype html><meta charset=utf-8><title>Meta sign-in</title>{STYLE}<body>{body}", status)


def _form(error: str = "", alias: str = "") -> HTMLResponse:
    err = f"<p style=color:#b00>{escape(error)}</p>" if error else ""
    if login_mode() == "instagram":
        head = (
            "<h2>Add an Instagram account</h2><p>Signs in with Facebook (Unified login) and saves the Instagram "
            "account you share; no Facebook Page needed.</p>"
        )
    else:
        head = (
            "<h2>Add a Facebook Page / Instagram account</h2>"
            "<p>Signs in with Facebook and saves the Page (and its linked Instagram account) here.</p>"
        )
    return _page(
        f"{head}{err}<form method=post>"
        f'<input name=alias placeholder="Alias, e.g. main" value="{escape(alias)}" required>'
        '<input type=password name=password placeholder="Server password" required>'
        "<button>Continue to Facebook</button></form>"
    )


def _put(data: dict) -> str:
    now = time.time()
    for k in [k for k, v in _pending.items() if v["exp"] < now]:
        del _pending[k]
    key = secrets.token_urlsafe(24)
    _pending[key] = {**data, "exp": now + TTL}
    return key


def _pop(key: str) -> dict | None:
    v = _pending.pop(key, None)
    return v if v and v["exp"] >= time.time() else None


def _done(acc) -> HTMLResponse:
    ig = f"Instagram <b>@{escape(acc.ig_username)}</b>" if acc.ig_username else "no linked Instagram account"
    return _page(
        f"<h2>Added '{escape(acc.alias)}'</h2><p>"
        + (f"Page <b>{escape(acc.page_name)}</b> with {ig}." if acc.page_id else f"{ig[0].upper()}{ig[1:]}.")
        + "</p>"
        "<p>You can close this tab.</p>"
    )


def _save(alias: str, page: dict, granted: list[str], token: str):
    return login.ig_save(alias, page["ig"], token) if "ig" in page else login.save(alias, page, granted)


def register(app: FastAPI, public_url: str, password: str) -> None:
    redirect = public_url.rstrip("/") + "/auth/meta/callback"

    @app.get("/auth/meta", include_in_schema=False)
    async def start_form() -> HTMLResponse:
        return _form()

    @app.post("/auth/meta", include_in_schema=False)
    async def start(request: Request):
        form = await request.form()
        alias, pw = str(form.get("alias", "")).strip().lower(), str(form.get("password", ""))
        if not hmac.compare_digest(pw.encode(), password.encode()):
            await asyncio.sleep(1)  # slows guessing
            return _form("Wrong password.", alias)
        try:
            validate_alias(alias)
            state = _put({"alias": alias})
            url = login.dialog_url(redirect, state)
        except Exception as e:  # noqa: BLE001 - shown to the owner
            return _form(str(e), alias)
        return RedirectResponse(url, status_code=303)

    @app.get("/auth/meta/callback", include_in_schema=False)
    async def callback(request: Request) -> HTMLResponse:
        q = request.query_params
        st = _pop(q.get("state", ""))
        if st is None:
            return _page(
                "<p>This sign-in link expired or was already used. <a href=/auth/meta>Start again</a>.</p>", 400
            )
        if "error" in q or "code" not in q:
            return _page(f"<p>Facebook sign-in was cancelled: {escape(q.get('error_description', ''))}</p>", 400)
        ig = login_mode() == "instagram"
        try:
            if ig:
                accounts, token = await anyio.to_thread.run_sync(login.unified_exchange, q["code"], redirect)
                pages = [{"id": a["id"], "name": "@" + a.get("username", a["id"]), "ig": a} for a in accounts]
                granted: list[str] = []
            else:
                pages, granted = await anyio.to_thread.run_sync(login.exchange, q["code"], redirect)
                token = ""
        except Exception as e:  # noqa: BLE001
            return _page(f"<p>{escape(str(e))}</p>", 400)
        if ig and not pages:
            return _page(
                "<h2>No Instagram account was shared</h2><p>On Facebook's screens, choose the Instagram account to "
                "share with this app. If it is not offered, add it to your Business portfolio first (Meta Business "
                "Suite &gt; Settings &gt; Accounts &gt; Instagram accounts). <a href=/auth/meta>Sign in again</a>.</p>",
                400,
            )
        if not pages:
            return _page(
                "<h2>No Page was shared</h2><p>Facebook returned no Pages for this login, so there is nothing to save. "
                "The Instagram account is reached through its linked Facebook Page, so the Page must be ticked too.</p>"
                "<ol><li>On Facebook open <b>Settings &amp; privacy &gt; Settings &gt; Business integrations</b> and "
                "remove this app (Facebook otherwise skips the choose screen next time).</li>"
                "<li><a href=/auth/meta>Sign in again</a> and tick <b>both</b> the Page and the Instagram account."
                "</li></ol>",
                400,
            )
        if len(pages) == 1:
            return _done(await anyio.to_thread.run_sync(_save, st["alias"], pages[0], granted, token))
        key = _put({"alias": st["alias"], "pages": pages, "granted": granted, "token": token})
        buttons = "".join(
            f'<form method=post action=/auth/meta/pick><input type=hidden name=key value="{key}">'
            f'<input type=hidden name=page value="{escape(p["id"])}"><button>{escape(p.get("name", p["id"]))}'
            + (
                f" + Instagram @{escape(p['instagram_business_account'].get('username', ''))}"
                if p.get("instagram_business_account")
                else ""
            )
            + "</button></form>"
            for p in pages
        )
        return _page(f"<h2>Which Page is '{escape(st['alias'])}'?</h2>{buttons}")

    @app.post("/auth/meta/pick", include_in_schema=False)
    async def pick(request: Request) -> HTMLResponse:
        form = await request.form()
        st = _pop(str(form.get("key", "")))
        page = next((p for p in (st or {}).get("pages", []) if p["id"] == form.get("page")), None)
        if st is None or page is None:
            return _page("<p>This choice expired. <a href=/auth/meta>Start again</a>.</p>", 400)
        try:
            acc = await anyio.to_thread.run_sync(_save, st["alias"], page, st["granted"], st["token"])
        except Exception as e:  # noqa: BLE001
            return _page(f"<p>{escape(str(e))}</p>", 400)
        return _done(acc)
