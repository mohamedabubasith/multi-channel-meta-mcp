"""Errors that tell the AI (and the person) what went wrong and what to do next."""

from __future__ import annotations

from mcp.server.mcpserver.exceptions import ToolError


class MetaError(ToolError):
    """A tool failure with a clear message. Raised as an MCP tool error (isError=true), not a crash."""


class RateLimitError(MetaError):
    pass


class AccountError(MetaError):
    pass


# Graph API error codes: https://developers.facebook.com/docs/graph-api/guides/error-handling
_RATE = {4, 17, 32, 613, 80001, 80002, 80006}
_LOGIN = {102, 190}
_PERMISSION = {10, 200, 3}
_HINTS = {
    190: "The saved login for '{alias}' expired or was revoked (password change, app removed). Run "
    "`mcmeta auth add {alias}` again.",
    10: "The app lacks a permission for this. Run `mcmeta auth add {alias}` again and approve every permission.",
    200: "The app lacks a permission for this. Run `mcmeta auth add {alias}` again and approve every permission.",
    100: "A value was rejected. Check the field named in the message.",
    9004: "Meta could not download the media URL. It must be a public https link that returns the file directly.",
    9007: "The media is not ready yet. Check it with the status tool, then publish.",
    36003: "The image's aspect ratio is not allowed (Instagram: 4:5 to 1.91:1 for feed photos).",
}


def from_graph_error(body: dict, status: int, alias: str = "") -> MetaError:
    """Turn a Graph API error body ({"error": {...}}) into a MetaError with a next step."""
    e = body.get("error", {}) if isinstance(body, dict) else {}
    code, sub = int(e.get("code") or 0), int(e.get("error_subcode") or 0)
    msg = e.get("error_user_msg") or e.get("message") or f"HTTP {status}"
    hint = (_HINTS.get(sub) or _HINTS.get(code, "")).format(alias=alias or "<alias>")
    if code in _RATE:
        cls, hint = RateLimitError, hint or "Meta's rate limit for this app or account was reached. Wait and retry."
    elif code in _LOGIN or code in _PERMISSION:
        cls = AccountError
    else:
        cls = MetaError
    text = f"Meta API error {status} (code {code}{f'/{sub}' if sub else ''}): {msg}"
    return cls(f"{text} Next step: {hint}" if hint else text)
