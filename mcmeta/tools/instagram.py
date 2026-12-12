"""Instagram: publish Reels, photos, carousels and stories; publish status; the 24-hour limit; the media list.

Publishing is two steps on Meta's side: make a container, then publish it once Meta has processed it. Videos are
sent to Meta by this server (resumable upload), so local files work; photos and carousel items must be public https
URLs, because Instagram fetches images itself.
"""

from __future__ import annotations

import time
from typing import Annotated, Literal

import anyio
from pydantic import Field

from .. import graph, notify
from ..auth.store import need_instagram, resolve
from ..config import GRAPH_VERSION
from ..errors import MetaError
from ..graph import RUPLOAD
from ..models.content import MediaItem, MediaList
from ..models.publish import PublishingLimit, PublishResult
from ..safety.guards import record_post
from . import _media
from ._registry import Account, PageToken, tool

POLL_S = 5.0
VIDEO_EXT_URL = (".mp4", ".mov")

Caption = Annotated[str, Field(max_length=2200, description="Caption, up to 2,200 characters (hashtags included).")]
Wait = Annotated[
    int,
    Field(
        ge=0,
        le=600,
        description="Seconds to wait for Meta to process the media before publishing. If it is not ready by then, "
        "the result says 'processing' and ig_publish_resume finishes the job later.",
    ),
]


async def _wait(account: str, container_id: str, timeout: int) -> str:
    deadline = time.monotonic() + timeout
    while True:
        r = await graph.get(account, container_id, {"fields": "status_code,status"})
        code = r.get("status_code", "")
        if code in ("FINISHED", "PUBLISHED"):
            return code
        if code in ("ERROR", "EXPIRED"):
            raise MetaError(
                f"Meta could not process the media ({code}): {r.get('status', '')}. Nothing was published. "
                "Check the format (Reels: MP4/MOV, H.264, 3 s-15 min; photos: JPEG) and try again."
            )
        if time.monotonic() >= deadline:
            return code or "IN_PROGRESS"
        await anyio.sleep(POLL_S)


async def _finish(account: str, ig: str, container_id: str, wait_seconds: int) -> PublishResult:
    alias = resolve(account).alias
    code = await _wait(account, container_id, wait_seconds)
    if code not in ("FINISHED", "PUBLISHED"):
        return PublishResult(
            account=alias,
            platform="instagram",
            status="processing",
            container_id=container_id,
            next_step=f"Meta is still processing it. Call ig_publish_resume with container_id={container_id} "
            "in a minute or two.",
        )
    if code == "PUBLISHED":
        return PublishResult(
            account=alias,
            platform="instagram",
            status="published",
            container_id=container_id,
            next_step="This container was already published; ig_media_list shows the post.",
        )
    res = await graph.post(account, f"{ig}/media_publish", {"creation_id": container_id}, audit_as="ig_publish")
    media_id = str(res["id"])
    try:
        link = (await graph.get(account, media_id, {"fields": "permalink"})).get("permalink", "")
    except MetaError:
        link = ""  # published; the link is a nice-to-have
    await notify.send("post.published", alias, f"Instagram: published {link or media_id}", {"id": media_id})
    return PublishResult(
        account=alias, platform="instagram", status="published", id=media_id, container_id=container_id, permalink=link
    )


async def _video_container(account: str, ig: str, params: dict, path) -> str:
    c = await graph.post(account, f"{ig}/media", {**params, "upload_type": "resumable"}, audit_as="ig_container")
    cid = str(c["id"])
    await graph.rupload(account, c.get("uri") or f"{RUPLOAD}/ig-api-upload/{GRAPH_VERSION}/{cid}", file=path)
    return cid


@tool(title="Publish to Instagram", write=True, idempotent=False)
async def ig_publish(
    account: Account,
    kind: Annotated[Literal["reel", "photo", "carousel", "story"], Field(description="What to post.")],
    caption: Caption = "",
    file_path: Annotated[str, Field(description="reel/story: a video file on this server.")] = "",
    video_url: Annotated[
        str, Field(description="reel/story: a public https video URL; this server downloads and checks it first.")
    ] = "",
    image_url: Annotated[
        str, Field(description="photo/story: a public https JPEG URL. Instagram fetches it itself.")
    ] = "",
    carousel_urls: Annotated[
        list[str],
        Field(description="carousel: 2-10 public https URLs, JPEG images or .mp4/.mov videos, in order."),
    ] = [],  # noqa: B006 - pydantic copies defaults
    share_to_feed: Annotated[bool, Field(description="reel: also show it in the main feed grid.")] = True,
    cover_url: Annotated[str, Field(description="reel: optional public https JPEG used as the cover.")] = "",
    allow_duplicate: Annotated[
        bool, Field(description="Post even if the same media was already posted on Instagram (blocked otherwise).")
    ] = False,
    wait_seconds: Wait = 120,
) -> PublishResult:
    """Publish a Reel, photo, carousel or story to the account's Instagram. Posts go live right away (Instagram's
    API has no scheduling). Before sending, the server checks the file, blocks repeats of media already posted on
    Instagram, and enforces the daily cap. Instagram allows 100 API posts per account per 24 hours
    (ig_publishing_limit shows the count)."""
    acc = resolve(account)
    ig = need_instagram(acc)
    warnings: list[str] = []
    if kind == "story" and caption:
        warnings.append("Stories have no caption; it was ignored.")
        caption = ""
    if kind == "carousel":
        if not 2 <= len(carousel_urls) <= 10:
            raise MetaError("A carousel needs 2-10 items in carousel_urls.")
        if any(not u.startswith("https://") for u in carousel_urls):
            raise MetaError("carousel_urls must all be public https:// URLs.")
        _media.guard(acc.alias, "instagram", caption, _media.url_key(*carousel_urls), [], allow_duplicate, warnings)
        children = []
        for u in carousel_urls:
            is_video = u.lower().split("?")[0].endswith(VIDEO_EXT_URL)
            item = {"media_type": "VIDEO", "video_url": u} if is_video else {"image_url": u}
            c = await graph.post(account, f"{ig}/media", {**item, "is_carousel_item": "true"}, audit_as="ig_container")
            children.append(str(c["id"]))
        for child in children:  # every item must be processed before the carousel container is made
            if await _wait(account, child, wait_seconds) not in ("FINISHED", "PUBLISHED"):
                raise MetaError(f"Carousel item {child} is still processing; try again with a longer wait_seconds.")
        c = await graph.post(
            account,
            f"{ig}/media",
            {"media_type": "CAROUSEL", "children": ",".join(children), "caption": caption},
            audit_as="ig_container",
        )
        cid, sha, frames, duration = str(c["id"]), _media.url_key(*carousel_urls), [], 0.0
    elif kind == "photo" or (kind == "story" and image_url):
        if file_path or video_url or not image_url.startswith("https://"):
            raise MetaError(f"A {kind} with an image needs image_url (a public https JPEG URL), and no video.")
        sha, frames, duration = _media.url_key(image_url), [], 0.0
        _media.guard(acc.alias, "instagram", caption, sha, frames, allow_duplicate, warnings)
        params = {"image_url": image_url, "caption": caption}
        if kind == "story":
            params = {"image_url": image_url, "media_type": "STORIES"}
        cid = str((await graph.post(account, f"{ig}/media", params, audit_as="ig_container"))["id"])
    elif kind in ("reel", "story"):
        if carousel_urls:
            raise MetaError("carousel_urls is only for kind='carousel'.")
        async with _media.source(file_path, video_url) as path:
            span = (3, 900) if kind == "reel" else (3, 60)
            sha, frames, duration, w = await _media.check_video(
                acc.alias, "instagram", path, caption, allow_duplicate, max_mb=300, seconds=span
            )
            warnings += w
            params = {"media_type": "REELS", "caption": caption, "share_to_feed": str(share_to_feed).lower()}
            if kind == "story":
                params = {"media_type": "STORIES"}
            if cover_url:
                params["cover_url"] = cover_url
            cid = await _video_container(account, ig, params, path)
    else:
        raise MetaError(f"Unknown kind '{kind}'.")
    result = await _finish(account, ig, cid, wait_seconds)
    record_post(acc.alias, "instagram", result.id or cid, caption, sha, frames, duration)
    result.warnings = warnings
    return result


@tool(title="Finish an Instagram post", write=True, idempotent=False)
async def ig_publish_resume(
    account: Account,
    container_id: Annotated[str, Field(description="The container_id ig_publish returned with status 'processing'.")],
    wait_seconds: Wait = 60,
) -> PublishResult:
    """Publish a post that ig_publish left as 'processing', once Meta has finished processing it. Safe to call
    again: a container that is already published reports so instead of posting twice."""
    ig = need_instagram(resolve(account))
    return await _finish(account, ig, container_id, wait_seconds)


@tool(title="Instagram publishing limit")
async def ig_publishing_limit(account: Account) -> PublishingLimit:
    """How many posts the account published through the API in the last 24 hours, and the limit (100)."""
    acc = resolve(account)
    r = await graph.get(account, f"{need_instagram(acc)}/content_publishing_limit", {"fields": "quota_usage,config"})
    row = (r.get("data") or [{}])[0]
    cfg = row.get("config", {})
    return PublishingLimit(
        account=acc.alias,
        used=int(row.get("quota_usage", 0)),
        limit=int(cfg.get("quota_total", 100)),
        window_hours=int(cfg.get("quota_duration", 86400)) // 3600,
    )


@tool(title="List Instagram media")
async def ig_media_list(
    account: Account,
    limit: Annotated[int, Field(ge=1, le=100, description="How many posts, newest first.")] = 25,
    page_token: PageToken = "",
) -> MediaList:
    """The account's Instagram posts, newest first: id, type, caption, link, time, likes and comment count."""
    acc = resolve(account)
    params = {
        "fields": "id,caption,media_product_type,permalink,timestamp,like_count,comments_count",
        "limit": limit,
    }
    if page_token:
        params["after"] = page_token
    r = await graph.get(account, f"{need_instagram(acc)}/media", params)
    items = [
        MediaItem(
            id=m["id"],
            kind=m.get("media_product_type", ""),
            caption=m.get("caption", ""),
            permalink=m.get("permalink", ""),
            timestamp=m.get("timestamp", ""),
            likes=m.get("like_count", 0),
            comments=m.get("comments_count", 0),
        )
        for m in r.get("data", [])
    ]
    paging = r.get("paging", {})
    nxt = paging.get("cursors", {}).get("after", "") if paging.get("next") else ""
    return MediaList(account=acc.alias, items=items, next_page_token=nxt)
