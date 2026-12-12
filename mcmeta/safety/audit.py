"""Append-only audit log of every Meta write this server makes."""

from __future__ import annotations

from .state import db


def record(account: str, method: str, *, target: str = "", ok: bool, detail: str = "") -> None:
    db().execute(
        "INSERT INTO audit(account, method, target, ok, detail) VALUES(?,?,?,?,?)",
        (account, method, target, int(ok), detail[:2000]),
    )


def recent(account: str = "", limit: int = 50) -> list[dict]:
    q = "SELECT ts, account, method, target, ok, detail FROM audit"
    args: tuple = ()
    if account:
        q += " WHERE account=?"
        args = (account,)
    q += " ORDER BY id DESC LIMIT ?"
    rows = db().execute(q, (*args, max(1, min(limit, 500)))).fetchall()
    keys = ("ts", "account", "method", "target", "ok", "detail")
    return [dict(zip(keys, r, strict=True)) | {"ok": bool(r[4])} for r in rows]
