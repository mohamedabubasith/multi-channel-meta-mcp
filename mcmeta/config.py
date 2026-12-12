"""Paths and settings.

Everything lives outside the repo, under the user's config and data folders:

- config dir (``MCMETA_CONFIG_DIR``, default ``~/.config/multi-channel-meta-mcp``):
  ``app.json`` (your Meta app id and secret), ``accounts.json`` (alias -> Page + Instagram account),
  ``config.toml`` (optional).
- data dir (``MCMETA_DATA_DIR``, default ``~/.local/share/multi-channel-meta-mcp``): ``state.db`` (audit log,
  upload fingerprints, OAuth tokens for remote connectors).

Page tokens are kept in the OS keychain, never in these folders (see ``auth/store.py``).
"""

from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

APP = "multi-channel-meta-mcp"
GRAPH_VERSION = os.environ.get("MCMETA_GRAPH_VERSION", "v26.0")

ALL_TOOLSETS = ("core",)
DEFAULT_TOOLSETS = ("core",)


def config_dir() -> Path:
    return Path(os.environ.get("MCMETA_CONFIG_DIR", Path.home() / ".config" / APP)).expanduser()


def data_dir() -> Path:
    return Path(os.environ.get("MCMETA_DATA_DIR", Path.home() / ".local" / "share" / APP)).expanduser()


def app_path() -> Path:
    return config_dir() / "app.json"


def meta_app() -> tuple[str, str, str]:
    """Your Meta app: (app id, app secret, Facebook Login for Business configuration id or "").
    From MCMETA_APP_ID / MCMETA_APP_SECRET / MCMETA_LOGIN_CONFIG_ID, else config_dir/app.json."""
    env = [os.environ.get(k, "") for k in ("MCMETA_APP_ID", "MCMETA_APP_SECRET", "MCMETA_LOGIN_CONFIG_ID")]
    raw = json.loads(app_path().read_text()) if app_path().exists() else {}
    keys = ("app_id", "app_secret", "config_id")
    app_id, secret, config_id = ((e or str(raw.get(k, ""))).strip() for e, k in zip(env, keys, strict=True))
    return app_id, secret, config_id


LOGINS = ("facebook", "instagram")


def login_mode() -> str:
    """MCMETA_LOGIN: `facebook` (default; Pages, and Instagram accounts linked to them) or `instagram` (Instagram
    professional accounts on their own, no Facebook Page needed; Facebook tools are hidden)."""
    mode = os.environ.get("MCMETA_LOGIN", "facebook").strip().lower()
    if mode not in LOGINS:
        raise ValueError(f"MCMETA_LOGIN must be facebook or instagram; got '{mode}'.")
    return mode


def ig_app() -> tuple[str, str]:
    """The Instagram app id and secret (Instagram use case > API setup with Instagram login), for MCMETA_LOGIN=instagram.
    From MCMETA_IG_APP_ID / MCMETA_IG_APP_SECRET, else ig_app_id / ig_app_secret in app.json."""
    raw = json.loads(app_path().read_text()) if app_path().exists() else {}
    return tuple(
        (os.environ.get(e, "") or str(raw.get(k, ""))).strip()
        for e, k in (("MCMETA_IG_APP_ID", "ig_app_id"), ("MCMETA_IG_APP_SECRET", "ig_app_secret"))
    )


@dataclass
class Settings:
    toolsets: tuple[str, ...] = DEFAULT_TOOLSETS
    read_only: bool = False


def parse_toolsets(value: str | None) -> tuple[str, ...]:
    if not value:
        return DEFAULT_TOOLSETS
    names = [v.strip().lower() for v in value.split(",") if v.strip()]
    if "all" in names:
        return ALL_TOOLSETS
    unknown = [n for n in names if n not in ALL_TOOLSETS]
    if unknown:
        raise ValueError(f"Unknown toolset(s): {', '.join(unknown)}. Choose from: {', '.join(ALL_TOOLSETS)}, all")
    return tuple(dict.fromkeys(names))


def load_settings(toolsets: str | None = None, read_only: bool | None = None) -> Settings:
    """Settings from config.toml, then environment, then explicit arguments (last wins)."""
    s = Settings()
    f = config_dir() / "config.toml"
    if f.exists():
        srv = tomllib.loads(f.read_text()).get("server", {})
        if "toolsets" in srv:
            s.toolsets = parse_toolsets(",".join(srv["toolsets"]))
        s.read_only = bool(srv.get("read_only", s.read_only))
    if os.environ.get("MCMETA_TOOLSETS"):
        s.toolsets = parse_toolsets(os.environ["MCMETA_TOOLSETS"])
    if os.environ.get("MCMETA_READ_ONLY"):
        s.read_only = os.environ["MCMETA_READ_ONLY"].lower() in ("1", "true", "yes")
    if toolsets:
        s.toolsets = parse_toolsets(toolsets)
    if read_only is not None:
        s.read_only = read_only
    return s
