"""Local file checks with ffprobe/ffmpeg: what the file is, and a fingerprint to spot re-uploads.

ffmpeg is optional. Without it, preflight still checks size and extension and the duplicate guard falls back to the
exact file hash (sha256), which catches the same file but not a re-encoded copy.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from ..config import data_dir
from ..errors import MetaError

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".wmv", ".flv", ".3gp", ".mpg", ".mpeg", ".mts"}
IMAGE_EXT = {".jpg", ".jpeg", ".png"}
MAX_VIDEO_BYTES = 4 * 1024**3  # Facebook's video limit: 4 GB (Instagram Reels: 300 MB, checked per tool)
MAX_IMAGE_BYTES = 8 * 1024**2  # Instagram's photo limit: 8 MB
FRAMES = 8


def safe_path(raw: str, allowed_ext: set[str], what: str) -> Path:
    """Resolve a local path the AI passed in. Only real files with the right extension; if MCMETA_MEDIA_DIRS is set
    (colon-separated folders), the file must be inside one of them."""
    p = Path(raw).expanduser().resolve()
    if not p.is_file():
        raise MetaError(f"{what} not found: {p}")
    if p.suffix.lower() not in allowed_ext:
        raise MetaError(f"{what} must be one of {', '.join(sorted(allowed_ext))}; got '{p.suffix}'.")
    dirs = [Path(d).expanduser().resolve() for d in os.environ.get("MCMETA_MEDIA_DIRS", "").split(":") if d]
    if dirs:
        dirs.append((data_dir() / "incoming").resolve())  # files sent to the REST API or downloaded from a URL
    if dirs and not any(p.is_relative_to(d) for d in dirs):
        raise MetaError(f"{p} is outside the allowed media folders (MCMETA_MEDIA_DIRS).")
    return p


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def have_ffmpeg() -> bool:
    return bool(shutil.which("ffprobe") and shutil.which("ffmpeg"))


@dataclass
class Probe:
    size_bytes: int
    duration_s: float = 0.0
    width: int = 0
    height: int = 0
    video_codec: str = ""
    audio_codec: str = ""
    fps: float = 0.0
    probed: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def vertical(self) -> bool:
        return self.height > self.width > 0


def probe(path: Path) -> Probe:
    pr = Probe(size_bytes=path.stat().st_size)
    if not have_ffmpeg():
        pr.notes.append("ffprobe not installed: length and size checks skipped.")
        return pr
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if out.returncode != 0:
        raise MetaError(f"ffprobe could not read the file (is it a valid video?): {out.stderr.strip()[:300]}")
    info = json.loads(out.stdout or "{}")
    pr.probed = True
    pr.duration_s = float(info.get("format", {}).get("duration") or 0)
    for s in info.get("streams", []):
        if s.get("codec_type") == "video" and not pr.video_codec:
            pr.video_codec = s.get("codec_name", "")
            pr.width, pr.height = int(s.get("width") or 0), int(s.get("height") or 0)
            rot = str(s.get("tags", {}).get("rotate", "")) or next(
                (str(d.get("rotation")) for d in s.get("side_data_list", []) if "rotation" in d), ""
            )
            if rot.lstrip("-") in ("90", "270"):
                pr.width, pr.height = pr.height, pr.width
            num, _, den = (s.get("avg_frame_rate") or "0/1").partition("/")
            pr.fps = round(float(num) / float(den or 1), 2) if float(den or 1) else 0.0
        elif s.get("codec_type") == "audio" and not pr.audio_codec:
            pr.audio_codec = s.get("codec_name", "")
    return pr


def frame_hashes(path: Path, duration_s: float) -> list[str]:
    """dHash (64-bit) of 8 frames spread over the video. Re-encodes, resizes and small edits keep most hashes."""
    if not have_ffmpeg() or duration_s <= 0:
        return []
    hashes = []
    for i in range(FRAMES):
        t = duration_s * (i + 0.5) / FRAMES
        out = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-ss",
                f"{t:.2f}",
                "-i",
                str(path),
                "-frames:v",
                "1",
                "-vf",
                "scale=9:8,format=gray",
                "-f",
                "rawvideo",
                "-",
            ],
            capture_output=True,
            timeout=60,
        )
        px = out.stdout
        if out.returncode != 0 or len(px) < 72:
            continue
        bits = 0
        for row in range(8):
            for col in range(8):
                bits = (bits << 1) | (px[row * 9 + col] > px[row * 9 + col + 1])
        hashes.append(f"{bits:016x}")
    return hashes


def frames_match(a: list[str], b: list[str], max_bits: int = 10) -> float:
    """Share of frame positions whose hashes differ by at most ``max_bits`` bits (0..1)."""
    pairs = list(zip(a, b, strict=False))
    if not pairs:
        return 0.0
    close = sum(bin(int(x, 16) ^ int(y, 16)).count("1") <= max_bits for x, y in pairs)
    return close / len(pairs)
