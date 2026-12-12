"""The named REST endpoints. Each one is a method + path that runs one tool; path parameters become tool inputs.

GET reads the other inputs from the query string, POST/PUT from a JSON body. A route with `files` takes
multipart/form-data instead: each file field is saved on the server and fills the named tool input. Every loaded
tool is also reachable as `POST /api/tools/{name}` with a JSON body.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Route:
    method: str
    path: str
    tool: str
    summary: str
    tag: str
    files: dict[str, str] = field(default_factory=dict)  # form file field -> tool input (a saved file path)
    required_files: tuple[str, ...] = ()


ROUTES: list[Route] = [
    Route("GET", "/api/accounts", "meta_accounts_list", "List accounts", "accounts"),
    Route(
        "POST",
        "/api/accounts/{account}/instagram",
        "ig_publish",
        "Publish to Instagram (URLs or server path)",
        "instagram",
    ),
    Route(
        "POST",
        "/api/accounts/{account}/instagram/file",
        "ig_publish",
        "Publish a Reel or story video to Instagram (multipart)",
        "instagram",
        files={"video": "file_path"},
        required_files=("video",),
    ),
    Route(
        "POST",
        "/api/accounts/{account}/instagram/{container_id}/resume",
        "ig_publish_resume",
        "Finish an Instagram post that was still processing",
        "instagram",
    ),
    Route("GET", "/api/accounts/{account}/instagram/limit", "ig_publishing_limit", "Posts used in 24 h", "instagram"),
    Route("GET", "/api/accounts/{account}/instagram/media", "ig_media_list", "List Instagram media", "instagram"),
    Route(
        "POST",
        "/api/accounts/{account}/facebook",
        "fb_publish",
        "Publish to the Facebook Page (URLs or server path)",
        "facebook",
    ),
    Route(
        "POST",
        "/api/accounts/{account}/facebook/file",
        "fb_publish",
        "Publish a Reel, video or photo file to the Facebook Page (multipart)",
        "facebook",
        files={"file": "file_path"},
        required_files=("file",),
    ),
    Route("GET", "/api/accounts/{account}/facebook/videos/{video_id}", "fb_publish_status", "Video status", "facebook"),
    Route("GET", "/api/accounts/{account}/facebook/posts", "fb_posts_list", "List Page posts", "facebook"),
]
