"""Shared test setup: a throwaway config/data dir, file token store, no ffmpeg, and a fake Graph API (no network)."""

from __future__ import annotations

import json

import httpx
import pytest

from mcmeta.auth.store import Account, add_account
from mcmeta.graph import Graph
from mcmeta.media import probe
from mcmeta.tools import instagram

PAGE, IG = "1001", "17841400000000001"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("MCMETA_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("MCMETA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("MCMETA_TOKEN_STORE", "file")
    for k in ("MCMETA_TOOLSETS", "MCMETA_READ_ONLY", "MCMETA_MEDIA_DIRS", "MCMETA_SERVE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(probe, "have_ffmpeg", lambda: False)
    monkeypatch.setattr(instagram, "POLL_S", 0)
    yield
    Graph.transport = Graph.sync_transport = None


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def account():
    acc = Account(alias="main", page_id=PAGE, page_name="Test Page", ig_user_id=IG, ig_username="testig")
    add_account(acc, json.dumps({"page_token": "PT"}))
    return "main"


@pytest.fixture
def meta():
    """`meta(METHOD, path_suffix, *bodies, status=200)` queues responses; the last one repeats.
    `meta.calls` records every request (method, path, form/body text, headers)."""
    routes: dict[tuple[str, str], list[tuple[int, dict]]] = {}
    calls: list[dict] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(
            {
                "method": req.method,
                "host": req.url.host,
                "path": req.url.path,
                "body": req.content,
                "headers": req.headers,
            }
        )
        for (m, suffix), queue in sorted(routes.items(), key=lambda kv: -len(kv[0][1])):
            if req.method == m and req.url.path.endswith(suffix):
                status, body = queue.pop(0) if len(queue) > 1 else queue[0]
                return httpx.Response(status, json=body)
        return httpx.Response(400, json={"error": {"message": f"no mock for {req.method} {req.url.path}", "code": 100}})

    def on(method: str, suffix: str, *bodies: dict, status: int = 200) -> None:
        routes[(method, suffix)] = [(status, b) for b in bodies]

    Graph.transport = httpx.MockTransport(handler)
    on.calls = calls
    return on


@pytest.fixture
def video(tmp_path):
    p = tmp_path / "clip.mp4"
    p.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"x" * 2048)
    return str(p)
