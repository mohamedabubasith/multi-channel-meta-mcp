"""Results of the list tools: Instagram media and Facebook Page posts."""

from __future__ import annotations

from pydantic import BaseModel


class MediaItem(BaseModel):
    id: str
    kind: str = ""  # Instagram: REELS / FEED / STORY; Facebook: the post's status_type
    caption: str = ""
    permalink: str = ""
    timestamp: str = ""
    likes: int = 0
    comments: int = 0


class MediaList(BaseModel):
    account: str
    items: list[MediaItem]
    next_page_token: str = ""
