"""Download a video or image from a URL into a temporary file, safely: https only, public addresses only (no
localhost, private, link-local or cloud-metadata addresses, checked on every redirect), a size cap, and only file
types the upload accepts. Used by the upload tools (`video_url`) and the REST API."""

from __future__ import annotations

import ipaddress
import os
import secrets
import socket
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse

from ..config import data_dir
from ..errors import MetaError

CHUNK = 1024 * 1024
TIMEOUT = 60
MAX_REDIRECTS = 5
CONTENT_EXT = {
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
    "video/x-matroska": ".mkv",
    "video/x-msvideo": ".avi",
    "video/mpeg": ".mpg",
    "image/jpeg": ".jpg",
    "image/png": ".png",
}


def max_bytes() -> int:
    return int(float(os.environ.get("MCMETA_MEDIA_MAX_MB", "2048")) * 1024**2)


def incoming_dir() -> Path:
    d = data_dir() / "incoming"
    d.mkdir(parents=True, exist_ok=True)
    return d


def check_url(url: str) -> None:
    """Refuse anything but https to a host whose every address is public."""
    u = urlparse(url)
    if u.scheme != "https" or not u.hostname:
        raise MetaError(f"Only https:// URLs are allowed; got '{url[:80]}'.")
    try:
        infos = socket.getaddrinfo(u.hostname, u.port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror as e:
        raise MetaError(f"Can't resolve {u.hostname}: {e}") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global or ip.is_multicast:
            raise MetaError(f"{u.hostname} points to a non-public address ({ip}); refused.")
    # ponytail: the address is checked, then urllib resolves again (DNS rebinding window); pin the IP if that matters


class _Redirects(urllib.request.HTTPRedirectHandler):
    max_redirections = MAX_REDIRECTS

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_Redirects)


def _ext(url: str, content_type: str, allowed: set[str]) -> str:
    ext = Path(urlparse(url).path).suffix.lower()
    if ext in allowed:
        return ext
    ext = CONTENT_EXT.get(content_type.split(";")[0].strip().lower(), "")
    if ext in allowed:
        return ext
    raise MetaError(
        f"The URL is not a supported file type (got '{content_type or 'unknown'}'); "
        f"allowed: {', '.join(sorted(allowed))}."
    )


def download(url: str, allowed: set[str]) -> Path:
    """Download to data_dir/incoming. The caller deletes the file (use `fetched`)."""
    check_url(url)
    limit = max_bytes()
    req = urllib.request.Request(url, headers={"User-Agent": "multi-channel-meta-mcp"})
    try:
        resp = _opener.open(req, timeout=TIMEOUT)
    except MetaError:
        raise
    except OSError as e:
        raise MetaError(f"Download failed: {e}") from e
    with resp:
        size = int(resp.headers.get("Content-Length") or 0)
        if size > limit:
            raise MetaError(
                f"The file is {size // 1024**2} MB; the limit is {limit // 1024**2} MB (MCMETA_MEDIA_MAX_MB)."
            )
        path = incoming_dir() / f"{secrets.token_hex(8)}{_ext(resp.url, resp.headers.get('Content-Type', ''), allowed)}"
        got = 0
        try:
            with path.open("wb") as out:
                while chunk := resp.read(CHUNK):
                    got += len(chunk)
                    if got > limit:
                        raise MetaError(f"The download passed the {limit // 1024**2} MB limit (MCMETA_MEDIA_MAX_MB).")
                    out.write(chunk)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
    return path


@contextmanager
def fetched(url: str, allowed: set[str]):
    """`with fetched(url, VIDEO_EXT) as path:` downloads, yields the path, and always deletes it."""
    path = download(url, allowed)
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)
