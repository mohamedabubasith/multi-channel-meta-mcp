"""Files sent in a multipart request: saved to the incoming folder with a size cap, deleted after the call."""

from __future__ import annotations

import secrets
from pathlib import Path

from starlette.datastructures import UploadFile

from ...media.fetch import incoming_dir, max_bytes
from ...media.probe import IMAGE_EXT, VIDEO_EXT
from .errors import ApiError

CHUNK = 1024 * 1024
ALLOWED = VIDEO_EXT | IMAGE_EXT  # the tool checks which kind it needs


async def save(upload: UploadFile, tool_input: str) -> Path:
    allowed = ALLOWED
    ext = Path(upload.filename or "").suffix.lower()
    if ext not in allowed:
        raise ApiError("invalid_input", f"'{upload.filename}' must be one of {', '.join(sorted(allowed))}.")
    path = incoming_dir() / f"{secrets.token_hex(8)}{ext}"
    limit, got = max_bytes(), 0
    try:
        with path.open("wb") as out:
            while chunk := await upload.read(CHUNK):
                got += len(chunk)
                if got > limit:
                    raise ApiError(
                        "invalid_input",
                        f"The file passed the {limit // 1024**2} MB limit.",
                        "Raise MCMETA_MEDIA_MAX_MB on the server, or send a smaller file.",
                    )
                out.write(chunk)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path
