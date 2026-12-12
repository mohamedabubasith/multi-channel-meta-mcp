"""Shared steps of the publish tools: where the video comes from, and the checks before anything is sent."""

from __future__ import annotations

import hashlib
from contextlib import asynccontextmanager
from pathlib import Path

import anyio

from ..errors import MetaError
from ..media import fetch
from ..media.probe import IMAGE_EXT, VIDEO_EXT, frame_hashes, probe, safe_path, sha256
from ..safety.guards import check_post


@asynccontextmanager
async def source(file_path: str, url: str, *, image: bool = False):
    """Yield a local Path: the server file, or a copy downloaded from `url` that is deleted afterwards."""
    if bool(file_path) == bool(url):
        raise MetaError(f"Give exactly one of file_path or {'image_url' if image else 'video_url'}.")
    allowed = IMAGE_EXT if image else VIDEO_EXT
    if file_path:
        yield safe_path(file_path, allowed, "Image file" if image else "Video file")
        return
    path = await anyio.to_thread.run_sync(fetch.download, url, allowed)
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)


def url_key(*urls: str) -> str:
    """A stand-in fingerprint for media Meta fetches itself (photos, carousels): the same URL counts as a repeat."""
    return "url:" + hashlib.sha256("\n".join(urls).encode()).hexdigest()


async def check_video(
    alias: str,
    platform: str,
    path: Path,
    caption: str,
    allow_duplicate: bool,
    *,
    max_mb: int = 0,
    seconds: tuple[float, float] = (0, 0),
) -> tuple[str, list[str], float, list[str]]:
    """Size, length and duplicate checks. Returns (sha256, frame hashes, duration, warnings); raises when blocked."""
    pr = await anyio.to_thread.run_sync(probe, path)
    warnings = list(pr.notes)
    if max_mb and pr.size_bytes > max_mb * 1024**2:
        raise MetaError(f"Post refused: the video is {pr.size_bytes // 1024**2} MB; {platform} allows {max_mb} MB.")
    lo, hi = seconds
    if pr.probed and hi and not lo <= pr.duration_s <= hi:
        warnings.append(f"{platform} expects {lo:g}-{hi:g} s here; this video is {pr.duration_s:.1f} s.")
    digest = await anyio.to_thread.run_sync(sha256, path)
    frames = await anyio.to_thread.run_sync(frame_hashes, path, pr.duration_s)
    guard(alias, platform, caption, digest, frames, allow_duplicate, warnings)
    return digest, frames, pr.duration_s, warnings


def guard(
    alias: str, platform: str, caption: str, sha: str, frames: list[str], allow_duplicate: bool, warnings: list[str]
) -> None:
    rep = check_post(alias, platform, caption, sha, frames, allow_duplicate=allow_duplicate)
    if not rep.ok:
        raise MetaError("Post refused: " + " ".join(rep.blocked))
    warnings.extend(rep.warnings)
