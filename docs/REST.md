# REST API

The HTTP server can also answer plain REST calls: JSON in, JSON out, one token header. It runs the same tool code as
the MCP endpoint, so inputs, checks, duplicate blocking and notices are identical.

## Turn it on

```bash
export MCMETA_HTTP_TOKEN=$(openssl rand -hex 32)
export MCMETA_SERVE=both          # mcp (default) | api | both
multi-channel-meta-mcp --transport http --host 0.0.0.0 --port 8765
```

| `MCMETA_SERVE` | Serves |
|---|---|
| `mcp` (default) | `/mcp` for AI clients (and the claude.ai login when OAuth is on) |
| `api` | `/api/*`, `/docs`, `/openapi.json` only |
| `both` | everything |

`/healthz` is always on and needs no token. Read-only mode applies to the API too.
Interactive docs: `https://<host>/docs`. The OpenAPI 3.1 document: `/openapi.json`.

## Endpoints

| Method and path | Tool |
|---|---|
| `GET /api/accounts` | `meta_accounts_list` |
| `POST /api/accounts/{account}/instagram` | `ig_publish` (JSON) |
| `POST /api/accounts/{account}/instagram/file` | `ig_publish` with a `video` file (multipart) |
| `POST /api/accounts/{account}/instagram/{container_id}/resume` | `ig_publish_resume` |
| `GET /api/accounts/{account}/instagram/limit` | `ig_publishing_limit` |
| `GET /api/accounts/{account}/instagram/media` | `ig_media_list` |
| `POST /api/accounts/{account}/facebook` | `fb_publish` (JSON) |
| `POST /api/accounts/{account}/facebook/file` | `fb_publish` with a `file` (multipart) |
| `GET /api/accounts/{account}/facebook/videos/{video_id}` | `fb_publish_status` |
| `GET /api/accounts/{account}/facebook/posts` | `fb_posts_list` |
| `POST /api/tools/{name}` | any loaded tool, inputs as a JSON object |

## Examples

```bash
H="Authorization: Bearer $MCMETA_HTTP_TOKEN"
curl -H "$H" https://<host>/api/accounts

# Instagram photo from a public URL
curl -H "$H" -H "Content-Type: application/json" https://<host>/api/accounts/main/instagram \
  -d '{"kind": "photo", "image_url": "https://example.com/photo.jpg", "caption": "Hello"}'

# Instagram Reel from a file on your computer
curl -H "$H" https://<host>/api/accounts/main/instagram/file \
  -F kind=reel -F caption="New reel" -F video=@clip.mp4

# Facebook link post, scheduled
curl -H "$H" -H "Content-Type: application/json" https://<host>/api/accounts/main/facebook \
  -d '{"kind": "text", "message": "Read this", "link": "https://example.com", "scheduled_at": "2026-12-20T09:30:00+05:30"}'
```

In n8n: the *HTTP Request* node, method POST, body *Form-Data*, a field of type *n8n Binary File* named `video`
(Instagram) or `file` (Facebook). Large uploads keep the request open until Meta has the file: raise the timeout.

## Responses

Success:

```json
{ "data": { "account": "main", "platform": "instagram", "status": "published", "id": "1790...", "permalink": "https://www.instagram.com/reel/..." },
  "meta": { "tool": "ig_publish", "request_id": "r_8f2c41a09b1e", "duration_ms": 18412, "next_page_token": "" } }
```

Errors follow [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457) (`application/problem+json`) with extra fields
`code`, `next_step`, `request_id` and `errors`. Every response carries an `X-Request-Id` header.

## Error codes

| HTTP | `code` | Meaning |
|---|---|---|
| 400 | <a id="invalid_input"></a>`invalid_input` | A value the tool can't use, or a body that is not JSON |
| 400 | <a id="meta_rejected"></a>`meta_rejected` | Meta refused the request; `detail` has its reason |
| 400 | <a id="post_refused"></a>`post_refused` | The pre-post check blocked it (duplicate, daily cap, file) |
| 401 | <a id="unauthorized"></a>`unauthorized` | Missing or wrong bearer token |
| 403 | <a id="account_login"></a>`account_login` | Unknown account, or its login is missing, expired or lacks a permission |
| 404 | <a id="not_found"></a>`not_found` | Unknown endpoint, tool or media |
| 422 | <a id="validation_failed"></a>`validation_failed` | Inputs don't match the schema; `errors` lists each field |
| 429 | <a id="rate_limited"></a>`rate_limited` | Meta's rate limit for the app or account was reached |
| 500 | <a id="internal"></a>`internal` | A bug; report the `request_id` |
