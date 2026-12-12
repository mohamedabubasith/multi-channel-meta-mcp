"""Results of the publish tools (Instagram and Facebook)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class PublishResult(BaseModel):
    account: str
    platform: Literal["instagram", "facebook"]
    status: Literal["published", "scheduled", "processing"]
    id: str = ""  # the published media / post / video id
    container_id: str = ""  # Instagram: the container, kept for ig_publish_resume while still processing
    permalink: str = ""
    warnings: list[str] = []
    next_step: str = ""


class PublishingLimit(BaseModel):
    account: str
    used: int
    limit: int
    window_hours: int = 24
