"""Optional notices after events (upload done, reply sent, video published, A/B winner): a Telegram message and/or
a JSON POST to your own webhook (for example an n8n flow that cross-posts a new Short to Instagram).

Off unless configured, and configured only through environment variables, so no secret lands in a config file:
  MCMETA_TELEGRAM_BOT_TOKEN              bot token from @BotFather
  MCMETA_TELEGRAM_CHAT_ID                default chat
  MCMETA_TELEGRAM_CHAT_ID_<ALIAS>        per-account chat (alias upper-cased, '-' as '_')
  MCMETA_WEBHOOK_URL                     receives {"event", "account", "text", "data"} as JSON
  MCMETA_WEBHOOK_SECRET                  optional: adds X-Mcmeta-Signature: sha256=<HMAC of the body>
A failing notice never fails the Meta action; it is logged instead.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import urllib.request

import anyio

log = logging.getLogger(__name__)
EVENTS = ("post.published", "test")


def _chat(account: str) -> str:
    key = "MCMETA_TELEGRAM_CHAT_ID_" + account.upper().replace("-", "_")
    return os.environ.get(key) or os.environ.get("MCMETA_TELEGRAM_CHAT_ID", "")


def configured(account: str = "") -> dict[str, bool]:
    return {
        "telegram": bool(os.environ.get("MCMETA_TELEGRAM_BOT_TOKEN") and _chat(account)),
        "webhook": bool(os.environ.get("MCMETA_WEBHOOK_URL")),
    }


def _post(url: str, body: bytes, headers: dict[str, str]) -> None:
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=10) as r:  # noqa: S310 - URL comes from the owner's env, https expected
        r.read()


def send_sync(event: str, account: str, text: str, data: dict | None = None) -> dict[str, str]:
    """Send to every configured target; returns {target: 'sent' | 'error: ...'} (never raises)."""
    out: dict[str, str] = {}
    token, chat = os.environ.get("MCMETA_TELEGRAM_BOT_TOKEN", ""), _chat(account)
    if token and chat:
        try:
            _post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json.dumps({"chat_id": chat, "text": text, "disable_web_page_preview": False}).encode(),
                {},
            )
            out["telegram"] = "sent"
        except Exception as e:  # noqa: BLE001
            out["telegram"] = f"error: {type(e).__name__}"  # never echo the URL: it holds the token
    url = os.environ.get("MCMETA_WEBHOOK_URL", "")
    if url:
        body = json.dumps({"event": event, "account": account, "text": text, "data": data or {}}).encode()
        headers = {"X-Mcmeta-Event": event}
        if secret := os.environ.get("MCMETA_WEBHOOK_SECRET"):
            headers["X-Mcmeta-Signature"] = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        try:
            _post(url, body, headers)
            out["webhook"] = "sent"
        except Exception as e:  # noqa: BLE001
            out["webhook"] = f"error: {type(e).__name__}"
    for k, v in out.items():
        if v != "sent":
            log.warning("notice %s for %s failed: %s", k, event, v)
    return out


async def send(event: str, account: str, text: str, data: dict | None = None) -> dict[str, str]:
    if not any(configured(account).values()):
        return {}
    return await anyio.to_thread.run_sync(send_sync, event, account, text, data)
