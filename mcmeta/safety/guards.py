"""Rules checked before any post: no double posts of the same media on the same platform, a daily cap.

Per-account limits come from ``config.toml``::

    [policy]                 # defaults for every account
    daily_posts = 25         # per account and platform, last 24 hours (Instagram's own cap is 100)
    similar_caption = 0.95   # 0..1, warn when a caption is this close to an earlier one (0 = off)

    [policy.main]            # overrides for the account with alias "main"
    daily_posts = 5
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from difflib import SequenceMatcher

from ..config import config_dir
from ..media.probe import frames_match
from .state import db


@dataclass
class Policy:
    daily_posts: int = 25
    similar_caption: float = 0.95


def policy_for(alias: str) -> Policy:
    f = config_dir() / "config.toml"
    p = Policy()
    if not f.exists():
        return p
    raw = tomllib.loads(f.read_text()).get("policy", {})
    for src in (raw, raw.get(alias, {})):
        if isinstance(src, dict):
            p.daily_posts = int(src.get("daily_posts", p.daily_posts))
            p.similar_caption = float(src.get("similar_caption", p.similar_caption))
    return p


@dataclass
class GuardReport:
    blocked: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.blocked


def _norm(t: str) -> str:
    return " ".join("".join(ch.lower() if ch.isalnum() else " " for ch in t).split())


def check_post(
    alias: str, platform: str, caption: str, sha: str, frames: list[str], *, allow_duplicate: bool = False
) -> GuardReport:
    """Same file (or a re-encoded copy) already posted on this platform, by any account: blocked. The same video on
    Instagram and on Facebook is normal cross-posting and allowed."""
    r = GuardReport()
    pol = policy_for(alias)
    since = (datetime.now(UTC) - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
    today = (
        db()
        .execute("SELECT COUNT(*) FROM uploads WHERE account=? AND platform=? AND ts>=?", (alias, platform, since))
        .fetchone()[0]
    )
    if pol.daily_posts and today >= pol.daily_posts:
        r.blocked.append(
            f"'{alias}' already has {today} {platform} posts in the last 24 hours (limit {pol.daily_posts}, set in "
            "config.toml [policy])."
        )
    dups = []
    rows = db().execute("SELECT account, media_id, caption, sha256, frames FROM uploads WHERE platform=?", (platform,))
    for acc, mid, cap, s, fr in rows:
        short = cap.splitlines()[0][:60] if cap else ""
        if sha and s == sha:
            dups.append(f"the exact same file was posted by '{acc}' as {mid} (\"{short}\")")
        elif frames and fr and frames_match(frames, fr.split()) >= 0.75:
            dups.append(f"this looks like the same video as {mid} on '{acc}' (\"{short}\"), re-encoded or trimmed")
        elif (
            pol.similar_caption
            and acc == alias
            and caption
            and SequenceMatcher(None, _norm(caption), _norm(cap)).ratio() >= pol.similar_caption
        ):
            r.warnings.append(f'caption is very close to an earlier post {mid}: "{short}"')
    if dups:
        target = r.warnings if allow_duplicate else r.blocked
        target.extend(("Duplicate: " + m) for m in dups[:3])
        if not allow_duplicate:
            r.blocked.append("If this is intended, call again with allow_duplicate=true.")
    return r


def record_post(
    alias: str, platform: str, media_id: str, caption: str, sha: str, frames: list[str], duration_s: float
) -> None:
    db().execute(
        "INSERT INTO uploads(account, platform, media_id, caption, sha256, frames, duration_s) VALUES(?,?,?,?,?,?,?)",
        (alias, platform, media_id, caption, sha, " ".join(frames), duration_s),
    )
