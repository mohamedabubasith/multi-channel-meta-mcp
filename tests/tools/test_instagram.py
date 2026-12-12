import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcmeta.tools import instagram as ig
from tests.conftest import IG

pytestmark = pytest.mark.anyio


async def test_reel_from_file_uploads_bytes_and_publishes(account, meta, video):
    meta("POST", f"{IG}/media", {"id": "C1", "uri": "https://rupload.facebook.com/ig-api-upload/v26.0/C1"})
    meta("POST", "/ig-api-upload/v26.0/C1", {"success": True})
    meta("GET", "/C1", {"status_code": "IN_PROGRESS"}, {"status_code": "FINISHED"})
    meta("POST", f"{IG}/media_publish", {"id": "M1"})
    meta("GET", "/M1", {"permalink": "https://www.instagram.com/reel/abc/"})
    r = await ig.ig_publish("main", "reel", caption="hello", file_path=video)
    assert (r.status, r.id, r.permalink) == ("published", "M1", "https://www.instagram.com/reel/abc/")
    create = meta.calls[0]
    assert b"upload_type=resumable" in create["body"] and b"media_type=REELS" in create["body"]
    up = meta.calls[1]
    assert up["headers"]["authorization"] == "OAuth PT" and up["headers"]["offset"] == "0"
    assert up["body"].startswith(b"\x00\x00\x00\x18ftyp")


async def test_same_reel_twice_is_blocked_but_facebook_cross_post_is_not(account, meta, video):
    from pathlib import Path

    from mcmeta.media.probe import sha256
    from mcmeta.safety.guards import check_post

    meta("POST", f"{IG}/media", {"id": "C1"})
    meta("POST", "/C1", {"success": True})
    meta("GET", "/C1", {"status_code": "FINISHED"})
    meta("POST", f"{IG}/media_publish", {"id": "M1"})
    meta("GET", "/M1", {"permalink": ""})
    await ig.ig_publish("main", "reel", file_path=video)
    with pytest.raises(ToolError, match="Post refused: Duplicate"):
        await ig.ig_publish("main", "reel", file_path=video)
    assert check_post("main", "facebook", "", sha256(Path(video)), []).ok


async def test_slow_processing_returns_container_then_resume(account, meta):
    meta("POST", f"{IG}/media", {"id": "C2"})
    meta("GET", "/C2", {"status_code": "IN_PROGRESS"})
    r = await ig.ig_publish("main", "photo", image_url="https://example.com/a.jpg", wait_seconds=0)
    assert (r.status, r.container_id) == ("processing", "C2") and "ig_publish_resume" in r.next_step
    meta("GET", "/C2", {"status_code": "FINISHED"})
    meta("POST", f"{IG}/media_publish", {"id": "M2"})
    meta("GET", "/M2", {"permalink": "https://www.instagram.com/p/x/"})
    r = await ig.ig_publish_resume("main", "C2")
    assert (r.status, r.id) == ("published", "M2")
    meta("GET", "/C2", {"status_code": "PUBLISHED"})
    r = await ig.ig_publish_resume("main", "C2")
    assert r.status == "published" and "already" in r.next_step
    assert sum(c["path"].endswith("media_publish") for c in meta.calls) == 1


async def test_carousel_makes_children_then_parent(account, meta):
    meta("POST", f"{IG}/media", {"id": "K1"}, {"id": "K2"}, {"id": "P1"})
    meta("GET", "/K1", {"status_code": "FINISHED"})
    meta("GET", "/K2", {"status_code": "FINISHED"})
    meta("GET", "/P1", {"status_code": "FINISHED"})
    meta("POST", f"{IG}/media_publish", {"id": "M3"})
    meta("GET", "/M3", {"permalink": ""})
    r = await ig.ig_publish(
        "main", "carousel", caption="two", carousel_urls=["https://e.com/1.jpg", "https://e.com/2.mp4"]
    )
    assert r.id == "M3"
    bodies = [c["body"] for c in meta.calls if c["method"] == "POST" and c["path"].endswith("/media")]
    assert b"image_url=" in bodies[0] and b"media_type=VIDEO" in bodies[1] and b"children=K1%2CK2" in bodies[2]


async def test_processing_error_and_bad_inputs(account, meta, video):
    meta("POST", f"{IG}/media", {"id": "C9"})
    meta("GET", "/C9", {"status_code": "ERROR", "status": "Error: unsupported format"})
    with pytest.raises(ToolError, match="could not process"):
        await ig.ig_publish("main", "photo", image_url="https://e.com/a.jpg")
    with pytest.raises(ToolError, match="image_url"):
        await ig.ig_publish("main", "photo", file_path=video)
    with pytest.raises(ToolError, match="2-10"):
        await ig.ig_publish("main", "carousel", carousel_urls=["https://e.com/1.jpg"])
    with pytest.raises(ToolError, match="exactly one"):
        await ig.ig_publish("main", "reel")


async def test_graph_errors_get_a_next_step(account, meta):
    meta("POST", f"{IG}/media", {"error": {"message": "Invalid OAuth access token", "code": 190}}, status=400)
    with pytest.raises(ToolError, match="Meta API error 400 .*Next step"):
        await ig.ig_publish("main", "photo", image_url="https://e.com/a.jpg")


async def test_account_without_instagram(meta):
    import json

    from mcmeta.auth.store import Account, add_account

    add_account(Account(alias="fbonly", page_id="2002"), json.dumps({"page_token": "x"}))
    with pytest.raises(ToolError, match="no linked Instagram"):
        await ig.ig_publishing_limit("fbonly")


async def test_limit_and_media_list(account, meta):
    meta(
        "GET",
        "content_publishing_limit",
        {"data": [{"quota_usage": 7, "config": {"quota_total": 100, "quota_duration": 86400}}]},
    )
    lim = await ig.ig_publishing_limit("main")
    assert (lim.used, lim.limit, lim.window_hours) == (7, 100, 24)
    meta(
        "GET",
        f"{IG}/media",
        {
            "data": [{"id": "M1", "caption": "c", "media_product_type": "REELS", "like_count": 3, "comments_count": 1}],
            "paging": {"cursors": {"after": "AFT"}, "next": "https://graph..."},
        },
    )
    lst = await ig.ig_media_list("main", limit=1)
    assert lst.items[0].kind == "REELS" and lst.items[0].likes == 3 and lst.next_page_token == "AFT"
