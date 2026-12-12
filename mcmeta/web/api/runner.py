"""Run a loaded tool by name with plain inputs, exactly as the MCP endpoint would: same input checks, same code."""

from __future__ import annotations

import time
from typing import Any

from pydantic import BaseModel

from ...models.common import Envelope, Meta
from .errors import ApiError


class Runner:
    def __init__(self, server) -> None:
        # ponytail: reads the SDK's tool manager (private); a public lookup would replace this if the SDK adds one
        self._tools = {t.name: t for t in server._tool_manager.list_tools()}

    def names(self) -> list[str]:
        return sorted(self._tools)

    def get(self, name: str):
        tool = self._tools.get(name)
        if tool is None:
            raise ApiError(
                "not_found",
                f"No tool named '{name}' on this server.",
                "GET /api/tools lists the tools this server loads (toolsets and read-only mode apply).",
            )
        return tool

    async def run(self, name: str, arguments: dict[str, Any], request_id: str) -> Envelope:
        tool = self.get(name)
        started = time.monotonic()
        validated = tool.fn_metadata.validate_arguments(arguments)  # ValidationError -> 422
        extra = {tool.context_kwarg: None} if tool.context_kwarg else {}
        result = await tool.fn_metadata.call_fn(tool.fn, tool.is_async, validated, extra)
        data = result.model_dump(mode="json") if isinstance(result, BaseModel) else result
        token = data.get("next_page_token", "") if isinstance(data, dict) else ""
        return Envelope(
            data=data,
            meta=Meta(
                tool=name,
                request_id=request_id,
                next_page_token=token or "",
                duration_ms=int((time.monotonic() - started) * 1000),
            ),
        )
