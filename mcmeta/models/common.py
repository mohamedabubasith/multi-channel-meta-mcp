"""Shapes every REST response uses.

Success: ``{"data": <the tool's result>, "meta": {...}}``.
Error: RFC 9457 Problem Details (``application/problem+json``) with three extra fields: ``code``, ``next_step`` and
``request_id``.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ErrorCode = Literal[
    "invalid_input",  # 400: a value the tool can't use
    "meta_rejected",  # 400: Meta refused the request
    "post_refused",  # 400: the pre-post check blocked it (duplicate, limits, file)
    "unauthorized",  # 401: missing or wrong token
    "account_login",  # 403: the account's saved login is missing, revoked, expired or lacks a permission
    "not_found",  # 404: unknown endpoint, tool, account or media
    "validation_failed",  # 422: the inputs don't match the schema
    "rate_limited",  # 429: Meta's rate limit for the app or account was reached
    "internal",  # 500: a bug; the request_id is in the server log
]

STATUS: dict[str, int] = {
    "invalid_input": 400,
    "meta_rejected": 400,
    "post_refused": 400,
    "unauthorized": 401,
    "account_login": 403,
    "not_found": 404,
    "validation_failed": 422,
    "rate_limited": 429,
    "internal": 500,
}


class Meta(BaseModel):
    tool: str = Field(description="The tool that ran (same name as the MCP tool).")
    request_id: str = Field(description="Quote this when reporting a problem; it is in the server log.")
    duration_ms: int
    next_page_token: str = Field("", description="Pass back as page_token for the next page; empty = last page.")


class Envelope(BaseModel):
    data: Any = Field(description="The tool's result.")
    meta: Meta


class Problem(BaseModel):
    """RFC 9457 Problem Details."""

    type: str = Field(description="URI that names the error code.")
    title: str
    status: int
    detail: str = Field(description="What went wrong, in plain words.")
    instance: str = Field(description="The request path.")
    code: ErrorCode
    next_step: str = Field("", description="What to do about it, when known.")
    request_id: str
    errors: list[dict[str, Any]] = Field(default_factory=list, description="Per-field problems (validation_failed).")
