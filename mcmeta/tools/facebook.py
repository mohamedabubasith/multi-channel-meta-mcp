"""Facebook Pages: publish Reels, videos, photos and text/link posts (now or scheduled); video status; posts list."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from pydantic import Field

from .. import graph, notify
from ..auth.store import need_page, resolve
from ..errors import MetaError
from ..models.content import MediaItem, MediaList
from ..models.publish import PublishResult
from ..safety.guards import record_post
from . import _media
from ._registry import Account, PageToken, tool


def _schedule(scheduled_at: str) -> dict:
    """Meta's scheduling fields, or {} to publish now. Facebook accepts 10 minutes to 30 days ahead."""
    if not scheduled_at:
        return {}
    try:
        when = datetime.fromisoformat(scheduled_at.replace("Z", "+00:00"))
    except ValueError as e:
        raise MetaError(
            f"scheduled_at must be an ISO 8601 time like 2026-12-20T09:30:00+05:30; got '{scheduled_at}'."
        ) from e
    if when.tzinfo is None:
        raise MetaError("scheduled_at needs a time zone, e.g. 2026-12-20T09:30:00+05:30 or ...Z for UTC.")
    now = datetime.now(UTC)
    if not now + timedelta(minutes=10) <= when <= now + timedelta(days=30):
        raise MetaError("scheduled_at must be between 10 minutes and 30 days from now.")
    return {"published": "false", "scheduled_publish_time": str(int(when.timestamp()))}


async def _link(account: str, obj_id: str) -> str:
    try:
        return (await graph.get(account, obj_id, {"fields": "permalink_url"})).get("permalink_url", "")
    except MetaError:
        return ""


@tool(title="Publish to a Facebook Page", write=True, idempotent=False)
async def fb_publish(
    account: Account,
    kind: Annotated[
        Literal["reel", "video", "photo", "text"], Field(description="What to post. 'text' may carry a link.")
    ],
    message: Annotated[str, Field(max_length=63206, description="The post text (video/Reel description).")] = "",
    file_path: Annotated[str, Field(description="reel/video/photo: a file on this server.")] = "",
    video_url: Annotated[
        str, Field(description="reel/video: a public https video URL; this server downloads and checks it first.")
    ] = "",
    image_url: Annotated[str, Field(description="photo: a public https image URL (Facebook fetches it).")] = "",
    link: Annotated[str, Field(description="text: a link to attach; Facebook shows its preview.")] = "",
    title: Annotated[str, Field(max_length=255, description="video: an optional title.")] = "",
    scheduled_at: Annotated[
        str,
        Field(description="Publish later: ISO 8601 time with zone, 10 minutes to 30 days ahead. Empty = now."),
    ] = "",
    allow_duplicate: Annotated[
        bool, Field(description="Post even if the same media was already posted on Facebook (blocked otherwise).")
    ] = False,
) -> PublishResult:
    """Publish to the account's Facebook Page, now or scheduled: a Reel (vertical video, 3-90 s), a regular video,
    a photo, or a text post with an optional link. Before sending, the server checks the file, blocks repeats of
    media already posted on Facebook, and enforces the daily cap. Videos keep processing on Meta's side after this
    returns; fb_publish_status shows when they are live."""
    acc = resolve(account)
    page, alias = need_page(acc), acc.alias
    sched = _schedule(scheduled_at)
    warnings: list[str] = []
    sha, frames, duration = "", [], 0.0

    if kind == "text":
        if not (message or link):
            raise MetaError("A text post needs message or link.")
        if file_path or video_url or image_url:
            raise MetaError("A text post takes no file; use kind='photo', 'video' or 'reel'.")
        _media.guard(alias, "facebook", message, "", [], allow_duplicate, warnings)
        data = {"message": message, **({"link": link} if link else {}), **sched}
        obj_id = str((await graph.post(account, f"{page}/feed", data, audit_as="fb_post"))["id"])
    elif kind == "photo":
        data = {"caption": message, **sched}
        if image_url and not file_path:
            if not image_url.startswith("https://"):
                raise MetaError("image_url must be a public https:// URL.")
            sha = _media.url_key(image_url)
            _media.guard(alias, "facebook", message, sha, [], allow_duplicate, warnings)
            res = await graph.post(account, f"{page}/photos", {**data, "url": image_url}, audit_as="fb_photo")
        else:
            async with _media.source(file_path, image_url, image=True) as path:
                sha = _media.sha256(path)
                _media.guard(alias, "facebook", message, sha, [], allow_duplicate, warnings)
                files = {"source": (path.name, path.read_bytes())}
                res = await graph.post(account, f"{page}/photos", data, files=files, audit_as="fb_photo")
        obj_id = str(res.get("post_id") or res["id"])
    elif kind in ("reel", "video"):
        if image_url or link:
            raise MetaError(f"A {kind} takes file_path or video_url, not image_url or link.")
        async with _media.source(file_path, video_url) as path:
            span = (3, 90) if kind == "reel" else (0, 0)
            sha, frames, duration, w = await _media.check_video(
                alias, "facebook", path, message, allow_duplicate, max_mb=4096, seconds=span
            )
            warnings += w
            if kind == "reel":
                start = await graph.post(account, f"{page}/video_reels", {"upload_phase": "start"}, audit_as="fb_reel")
                obj_id = str(start["video_id"])
                await graph.rupload(account, start["upload_url"], file=path)
                finish = {
                    "upload_phase": "finish",
                    "video_id": obj_id,
                    "description": message,
                    "video_state": "SCHEDULED" if sched else "PUBLISHED",
                }
                if sched:
                    finish["scheduled_publish_time"] = sched["scheduled_publish_time"]
                await graph.post(account, f"{page}/video_reels", finish, audit_as="fb_reel", target=obj_id)
            else:
                # ponytail: one multipart request (Graph accepts up to 1 GB this way); resumable upload if bigger
                data = {"description": message, **({"title": title} if title else {}), **sched}
                files = {"source": (path.name, path.read_bytes())}
                obj_id = str(
                    (await graph.post(account, f"{page}/videos", data, files=files, audit_as="fb_video"))["id"]
                )
    else:
        raise MetaError(f"Unknown kind '{kind}'.")

    record_post(alias, "facebook", obj_id, message, sha, frames, duration)
    is_video = kind in ("reel", "video")
    status = "scheduled" if sched else ("processing" if is_video else "published")
    permalink = "" if is_video else await _link(account, obj_id)
    if status == "published":
        await notify.send("post.published", alias, f"Facebook: published {permalink or obj_id}", {"id": obj_id})
    return PublishResult(
        account=alias,
        platform="facebook",
        status=status,
        id=obj_id,
        permalink=permalink,
        warnings=warnings,
        next_step=f"fb_publish_status with video_id={obj_id} shows when it is live." if is_video else "",
    )


@tool(title="Facebook video status")
async def fb_publish_status(
    account: Account,
    video_id: Annotated[str, Field(description="The id fb_publish returned for a reel or video.")],
) -> PublishResult:
    """Whether a Reel or video posted with fb_publish has finished processing and is live (or scheduled)."""
    alias = resolve(account).alias
    r = await graph.get(account, video_id, {"fields": "status,permalink_url"})
    st = r.get("status", {})
    if st.get("video_status") == "error":
        err = (st.get("processing_phase", {}).get("errors") or [{}])[0].get("message", "")
        raise MetaError(f"Facebook could not process video {video_id}: {err or 'unknown error'}. Post it again.")
    phase = st.get("publishing_phase", {}).get("publish_status", "")
    if phase == "scheduled":
        status = "scheduled"
    elif st.get("video_status") == "ready" and phase in ("", "published"):
        status = "published"
    else:
        status = "processing"
    return PublishResult(
        account=alias,
        platform="facebook",
        status=status,
        id=video_id,
        permalink=r.get("permalink_url", ""),
        next_step="Check again in a minute." if status == "processing" else "",
    )


@tool(title="List Facebook posts")
async def fb_posts_list(
    account: Account,
    limit: Annotated[int, Field(ge=1, le=100, description="How many posts, newest first.")] = 25,
    page_token: PageToken = "",
) -> MediaList:
    """The Page's published posts, newest first: id, type, text, link, time, reactions and comment count."""
    acc = resolve(account)
    params = {
        "fields": "id,message,status_type,permalink_url,created_time,"
        "reactions.summary(total_count).limit(0),comments.summary(total_count).limit(0)",
        "limit": limit,
    }
    if page_token:
        params["after"] = page_token
    r = await graph.get(account, f"{need_page(acc)}/posts", params)
    items = [
        MediaItem(
            id=p["id"],
            kind=p.get("status_type", ""),
            caption=p.get("message", ""),
            permalink=p.get("permalink_url", ""),
            timestamp=p.get("created_time", ""),
            likes=p.get("reactions", {}).get("summary", {}).get("total_count", 0),
            comments=p.get("comments", {}).get("summary", {}).get("total_count", 0),
        )
        for p in r.get("data", [])
    ]
    paging = r.get("paging", {})
    nxt = paging.get("cursors", {}).get("after", "") if paging.get("next") else ""
    return MediaList(account=acc.alias, items=items, next_page_token=nxt)
