"""Every tool must work in every client: Claude, OpenAI (strict), Gemini, OpenCode, Antigravity."""

import json
import re

import pytest
from mcp.client import Client

from mcmeta.config import Settings, parse_toolsets
from mcmeta.server import build_server

pytestmark = pytest.mark.anyio
NAME = re.compile(r"^(ig|fb|meta)_[a-z0-9_]+$")
BANNED = ("$ref", "anyOf", "oneOf", "allOf", '"format"', "$defs")


async def _tools(settings):
    async with Client(build_server(settings)) as c:
        r = await c.list_tools()
    return r.tools


async def test_every_tool_is_portable():
    tools = await _tools(Settings(toolsets=parse_toolsets("all")))
    assert tools, "no tools registered"
    assert [t.name for t in tools] == sorted(t.name for t in tools), "tools must be listed in a fixed order"
    for t in tools:
        assert NAME.match(t.name) and len(t.name) <= 40, t.name
        assert t.description and len(t.description) > 40, f"{t.name}: write a real description"
        assert t.annotations is not None and t.annotations.read_only_hint is not None, t.name
        schema = json.dumps(t.input_schema)
        for word in BANNED:
            assert word not in schema, f"{t.name}: {word} in input schema breaks some clients"
        assert t.input_schema.get("type") == "object"
        assert t.output_schema, f"{t.name}: return a pydantic model so clients get structured output"


async def test_read_only_mode_hides_writes():
    tools = await _tools(Settings(toolsets=parse_toolsets("all"), read_only=True))
    assert all(t.annotations.read_only_hint for t in tools)
