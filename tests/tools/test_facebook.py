from datetime import UTC, datetime, timedelta

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcmeta.tools import facebook as fb
from tests.conftest import PAGE

pytestmark = pytest.mark.anyio


async def test_scheduled_link_post(account, meta):
    meta("POST", f"{PAGE}/feed", {"id": f"{PAGE}_9"})
    when = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    r = await fb.fb_publish("main", "text", message="hi", link="https://example.com", scheduled_at=when)
    assert (r.status, r.id) == ("scheduled", f"{PAGE}_9")
    body = meta.calls[0]["body"]
    assert b"published=false" in body and b"scheduled_publish_time=" in body and b"link=" in body


async def test_bad_schedule_times(account):
    for bad in ("tomorrow", "2026-12-20T09:30:00", (datetime.now(UTC) + timedelta(minutes=2)).isoformat()):
        with pytest.raises(ToolError, match="scheduled_at"):
            await fb.fb_publish("main", "text", message="x", scheduled_at=bad)


async def test_photo_by_url_and_by_file(account, meta, tmp_path):
    meta("POST", f"{PAGE}/photos", {"id": "P1", "post_id": f"{PAGE}_P1"})
    meta("GET", f"/{PAGE}_P1", {"permalink_url": "https://www.facebook.com/x"})
    r = await fb.fb_publish("main", "photo", message="cap", image_url="https://e.com/a.jpg")
    assert (r.status, r.id, r.permalink) == ("published", f"{PAGE}_P1", "https://www.facebook.com/x")
    img = tmp_path / "b.png"
    img.write_bytes(b"\x89PNG....")
    await fb.fb_publish("main", "photo", file_path=str(img))
    assert b'name="source"' in meta.calls[-2]["body"]


async def test_reel_three_phases(account, meta, video):
    meta(
        "POST",
        f"{PAGE}/video_reels",
        {"video_id": "V1", "upload_url": "https://rupload.facebook.com/video-upload/v26.0/V1"},
        {"success": True},
    )
    meta("POST", "/video-upload/v26.0/V1", {"success": True})
    r = await fb.fb_publish("main", "reel", message="desc", file_path=video)
    assert (r.status, r.id) == ("processing", "V1") and "fb_publish_status" in r.next_step
    finish = meta.calls[2]["body"]
    assert b"upload_phase=finish" in finish and b"video_state=PUBLISHED" in finish
    meta("GET", "/V1", {"status": {"video_status": "ready", "publishing_phase": {"publish_status": "published"}}})
    assert (await fb.fb_publish_status("main", "V1")).status == "published"
    meta(
        "GET", "/V1", {"status": {"video_status": "error", "processing_phase": {"errors": [{"message": "bad codec"}]}}}
    )
    with pytest.raises(ToolError, match="bad codec"):
        await fb.fb_publish_status("main", "V1")


async def test_posts_list(account, meta):
    meta(
        "GET",
        f"{PAGE}/posts",
        {
            "data": [
                {
                    "id": "1",
                    "message": "m",
                    "reactions": {"summary": {"total_count": 4}},
                    "comments": {"summary": {"total_count": 2}},
                }
            ]
        },
    )
    r = await fb.fb_posts_list("main")
    assert (r.items[0].likes, r.items[0].comments, r.next_page_token) == (4, 2, "")
