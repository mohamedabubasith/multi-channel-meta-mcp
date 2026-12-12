"""A small async client for the Meta Graph API: Page-token calls, resumable uploads to rupload.facebook.com, error
mapping and the audit log. Tests swap `Graph.transport` for an httpx.MockTransport."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import httpx

from .auth.store import Account, load_token, resolve, save_token
from .config import GRAPH_VERSION
from .errors import AccountError, MetaError, from_graph_error
from .safety import audit

GRAPH = "https://graph.facebook.com"
IG_GRAPH = "https://graph.instagram.com"
REFRESH_BEFORE = 15 * 86400  # renew an Instagram-login token when it has less than 15 days left
RUPLOAD = "https://rupload.facebook.com"
TIMEOUT = httpx.Timeout(60.0, read=600.0)


class Graph:
    transport: httpx.AsyncBaseTransport | None = None  # tests set a MockTransport
    sync_transport: httpx.BaseTransport | None = None

    @classmethod
    def client(cls) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=cls.transport, timeout=TIMEOUT, follow_redirects=False)


def page_token(acc: Account) -> str:
    """The account's access token. Instagram-login tokens last 60 days; this renews them when under 15 days remain
    (each use extends them, so an account used at least every ~45 days never expires)."""
    raw = load_token(acc.alias)
    if not raw:
        raise AccountError(f"No saved login for '{acc.alias}'. Sign it in again (/auth/meta or `mcmeta auth add`).")
    tok = json.loads(raw)
    if acc.login != "instagram":
        return tok["page_token"]
    now = time.time()
    if tok.get("expires_at", 0) < now:
        raise AccountError(f"The Instagram login for '{acc.alias}' expired. Sign it in again at /auth/meta.")
    if tok["expires_at"] - now < REFRESH_BEFORE and now - tok.get("issued_at", 0) > 86400:
        try:
            with httpx.Client(transport=Graph.sync_transport, timeout=30) as c:
                r = c.get(
                    f"{IG_GRAPH}/refresh_access_token",
                    params={"grant_type": "ig_refresh_token", "access_token": tok["ig_token"]},
                ).json()
            tok = {
                "ig_token": r["access_token"],
                "issued_at": now,
                "expires_at": now + int(r.get("expires_in", 5184000)),
            }
            save_token(acc.alias, json.dumps(tok))
        except (httpx.HTTPError, KeyError, ValueError):
            pass  # still valid for days; try again next call
    return tok["ig_token"]


def url(path: str, acc: Account | None = None) -> str:
    host = IG_GRAPH if acc is not None and acc.login == "instagram" else GRAPH
    return f"{host}/{GRAPH_VERSION}/{path.lstrip('/')}"


async def _send(method: str, target: str, *, alias: str, token: str, **kw) -> Any:
    try:
        async with Graph.client() as c:
            r = await c.request(method, target, headers={"Authorization": f"Bearer {token}"}, **kw)
    except httpx.HTTPError as e:
        raise MetaError(f"Could not reach Meta ({type(e).__name__}: {e}). Try again.") from e
    try:
        body = r.json()
    except ValueError:
        body = {"error": {"message": r.text[:300]}}
    if r.status_code >= 400 or (isinstance(body, dict) and "error" in body):
        raise from_graph_error(body, r.status_code, alias)
    return body


async def get(account: str, path: str, params: dict | None = None) -> Any:
    acc = resolve(account)
    return await _send("GET", url(path, acc), alias=acc.alias, token=page_token(acc), params=params or {})


async def post(
    account: str,
    path: str,
    data: dict | None = None,
    *,
    files: dict | None = None,
    audit_as: str = "",
    target: str = "",
) -> Any:
    """A write. Recorded in the audit log, whether it worked or not."""
    acc = resolve(account)
    try:
        res = await _send("POST", url(path, acc), alias=acc.alias, token=page_token(acc), data=data or {}, files=files)
    except MetaError as e:
        audit.record(acc.alias, audit_as or f"POST {path}", target=target, ok=False, detail=str(e)[:300])
        raise
    audit.record(acc.alias, audit_as or f"POST {path}", target=target or str(res.get("id", "")), ok=True)
    return res


async def delete(account: str, path: str, *, audit_as: str = "") -> Any:
    acc = resolve(account)
    try:
        res = await _send("DELETE", url(path, acc), alias=acc.alias, token=page_token(acc))
    except MetaError as e:
        audit.record(acc.alias, audit_as or f"DELETE {path}", target=path, ok=False, detail=str(e)[:300])
        raise
    audit.record(acc.alias, audit_as or f"DELETE {path}", target=path, ok=True)
    return res


async def rupload(account: str, upload_url: str, *, file: Path | None = None, file_url: str = "") -> Any:
    """Send a video to rupload.facebook.com: the bytes of a local file, or a public URL Meta fetches itself."""
    acc = resolve(account)
    headers = {"Authorization": f"OAuth {page_token(acc)}"}
    if file is not None:
        headers.update(
            {"offset": "0", "file_size": str(os.path.getsize(file)), "Content-Type": "application/octet-stream"}
        )
        content: Any = file.read_bytes()  # ponytail: whole file in memory; stream in chunks for multi-GB videos
    else:
        headers["file_url"] = file_url
        content = b""
    try:
        async with Graph.client() as c:
            r = await c.post(upload_url, headers=headers, content=content)
    except httpx.HTTPError as e:
        raise MetaError(f"Upload interrupted ({type(e).__name__}: {e}). Nothing was published; try again.") from e
    try:
        body = r.json()
    except ValueError:
        body = {"error": {"message": r.text[:300]}}
    if r.status_code >= 400 or (isinstance(body, dict) and ("error" in body or body.get("success") is False)):
        raise from_graph_error(body if "error" in body else {"error": {"message": str(body)}}, r.status_code, acc.alias)
    return body
