# Multi-Channel Meta MCP Server

**Post to many Facebook Pages and Instagram accounts from one server.** Connect Claude Code, Claude Desktop,
claude.ai, OpenAI Codex, Google Antigravity, Gemini CLI, OpenCode or any Model Context Protocol (MCP) client, or call
it as a plain REST API. Publish Instagram Reels, photos, carousels and stories, and Facebook Reels, videos, photos
and link posts (now or scheduled). Every action names its account, so the AI never posts to the wrong Page.

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](pyproject.toml)
[![MCP](https://img.shields.io/badge/MCP-2026--07--28-6E56CF)](https://modelcontextprotocol.io)
[![CI](https://github.com/mohamedabubasith/multi-channel-meta-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/mohamedabubasith/multi-channel-meta-mcp/actions/workflows/ci.yml)

> **Status: early (v0.1).** Publishing and listing work and are tested against a fake Graph API. Comments and
> insights come next. See the [roadmap](#roadmap). Sister project:
> [multi-channel-youtube-mcp](https://github.com/mohamedabubasith/multi-channel-youtube-mcp).

## Why this server?

- **Many accounts, one server.** Add each Facebook Page once with an alias (`main`, `food`, `news`...); its linked
  Instagram professional account comes with it. Every tool takes an `account` and refuses to guess.
- **Local files work for video.** Videos are sent to Meta by the server (resumable upload), so a file on disk or a
  download URL both work. Photos and carousel items are public URLs (Instagram fetches images itself).
- **Safe by design.** Page tokens live in your OS keychain. The same video (even re-encoded) can't be posted twice
  on the same platform by accident; cross-posting one video to Instagram and Facebook is fine. Each account has a
  daily cap, every write goes to an audit log, and `--read-only` hides every tool that posts.
- **MCP and REST from one process.** `MCMETA_SERVE=mcp|api|both` picks what is exposed. The REST API returns
  `{data, meta}` and RFC 9457 errors, with interactive docs at `/docs`.
- **Works in every client.** Flat, strict-mode-safe JSON schemas (tested), structured output, tool annotations, and
  errors that say what to do next.

## What you need

- An Instagram **professional** account (Business or Creator). With `MCMETA_LOGIN=instagram` that is all; with
  the default `MCMETA_LOGIN=facebook` you also need a **Facebook Page** you manage, linked to the Instagram account.
- **Your own Meta app.** This repository has no app of its own: whoever runs the server creates a free app at
  developers.facebook.com and keeps its secret on their machine. It is only used to sign in your own Pages.
  Step by step: [docs/SETUP_META.md](docs/SETUP_META.md).

## Quick start

1. **Meta app (once):** follow [docs/SETUP_META.md](docs/SETUP_META.md), then save the id and secret:
   ```bash
   mkdir -p ~/.config/multi-channel-meta-mcp
   echo '{"app_id": "YOUR_APP_ID", "app_secret": "YOUR_APP_SECRET"}' > ~/.config/multi-channel-meta-mcp/app.json
   chmod 600 ~/.config/multi-channel-meta-mcp/app.json
   ```
2. **Add your Pages** (a browser opens; sign in and pick the Page):
   ```bash
   uvx --from git+https://github.com/mohamedabubasith/multi-channel-meta-mcp mcmeta auth add main
   uvx --from git+https://github.com/mohamedabubasith/multi-channel-meta-mcp mcmeta doctor
   ```
3. **Connect your AI client:**
   ```bash
   claude mcp add meta -- uvx --from git+https://github.com/mohamedabubasith/multi-channel-meta-mcp multi-channel-meta-mcp   # Claude Code
   codex mcp add meta -- uvx --from git+https://github.com/mohamedabubasith/multi-channel-meta-mcp multi-channel-meta-mcp    # OpenAI Codex
   ```
   Other clients use the same command (`uvx --from git+https://... multi-channel-meta-mcp`) in their MCP config.
4. Ask: *"List my Meta accounts"*, *"Post ~/clips/today.mp4 as a Reel on main's Instagram with this caption..."*,
   *"Schedule a link post on the food Page for tomorrow 9am IST"*.

## Tools

| Tool | What it does |
|---|---|
| `meta_accounts_list` | The Pages and Instagram accounts added to this server |
| `ig_publish` | Instagram Reel, photo, carousel (2-10 items) or story |
| `ig_publish_resume` | Finish an Instagram post that was still processing |
| `ig_publishing_limit` | Posts used in the last 24 hours (Instagram allows 100) |
| `ig_media_list` | Recent Instagram posts with likes and comment counts |
| `fb_publish` | Facebook Reel, video, photo or text/link post, now or scheduled (10 min-30 days) |
| `fb_publish_status` | Whether a Facebook video or Reel finished processing |
| `fb_posts_list` | Recent Page posts with reactions and comment counts |

Full inputs: [docs/TOOLS.md](docs/TOOLS.md). Options: `--read-only`, `--transport http`.

## HTTP mode, REST API and claude.ai

- **HTTP:** `MCMETA_HTTP_TOKEN=$(openssl rand -hex 32) multi-channel-meta-mcp --transport http --host 0.0.0.0`
  serves the tools over Streamable HTTP at `/mcp` with a bearer token.
- **REST API:** set `MCMETA_SERVE=both` (or `api`). See [docs/REST.md](docs/REST.md).
- **claude.ai connector:** with `MCMETA_PUBLIC_URL=https://<host>` set, add `https://<host>/mcp` as a custom
  connector in claude.ai and approve it once with the server password (`MCMETA_OAUTH_PASSWORD`, or the HTTP token).
- **Sign in on the server:** with `MCMETA_PUBLIC_URL` set, open `https://<host>/auth/meta`, type an alias and the
  server password, and pick the Page on Facebook.
- **Or move logins:** sign in on your own computer, then `mcmeta auth export` and paste the line into
  `mcmeta auth import` on the server (it carries the app id and secret too, so treat it as a secret).
- **Docker:** `docker build -t mcmeta .` then
  `docker run -p 8765:8765 -e MCMETA_HTTP_TOKEN=... -v ~/.config/multi-channel-meta-mcp:/config mcmeta`.
- **Notices:** `MCMETA_TELEGRAM_BOT_TOKEN` + `MCMETA_TELEGRAM_CHAT_ID` (or `_<ALIAS>` per account) and/or
  `MCMETA_WEBHOOK_URL` get a message after each published post.

| Variable | Default | Meaning |
|---|---|---|
| `MCMETA_SERVE` | `mcp` | `mcp`, `api` or `both` |
| `MCMETA_LOGIN` | `facebook` | `facebook` (Pages + linked Instagram) or `instagram` (Instagram only, no Page; hides Facebook tools) |
| `MCMETA_IG_APP_ID`, `MCMETA_IG_APP_SECRET` | | Instagram app id and secret, for `MCMETA_LOGIN=instagram` |
| `MCMETA_HTTP_TOKEN` | | Bearer token, at least 24 characters; required off localhost |
| `MCMETA_PUBLIC_URL` | | Public https address; turns on the claude.ai login |
| `MCMETA_APP_ID`, `MCMETA_APP_SECRET` | | Instead of `app.json` |
| `MCMETA_LOGIN_CONFIG_ID` | | Facebook Login for Business configuration id, if your app uses one |
| `MCMETA_TOKEN_STORE` | keychain | `file` for servers and containers without a keychain |
| `MCMETA_MEDIA_DIRS` | | Colon-separated folders local files must be in |
| `MCMETA_MEDIA_MAX_MB` | `2048` | Size cap for uploaded and downloaded files |
| `MCMETA_READ_ONLY` | | `1` hides every tool that posts |
| `MCMETA_GRAPH_VERSION` | `v26.0` | Graph API version |

Daily caps and the duplicate rules are set in `~/.config/multi-channel-meta-mcp/config.toml`:

```toml
[policy]
daily_posts = 25        # per account and platform, last 24 hours
[policy.main]
daily_posts = 5
```

## Roadmap

- **v0.1 - publish:** Instagram and Facebook publishing, lists, duplicate guard, REST API, claude.ai login. (This.)
- **v0.2 - engage:** comment inbox across accounts, replies, hide/delete comments.
- **v0.3 - grow:** Page and Instagram insights, per-post reach and plays.

## Development

```bash
uv sync --group dev
uv run black . && uv run ruff check . && uv run pytest
npx @modelcontextprotocol/inspector uv run multi-channel-meta-mcp
```

Layout: `mcmeta/server.py` builds the server, `mcmeta/tools/` has one file per platform, `mcmeta/graph.py` talks to
the Graph API, `mcmeta/models/` holds the result shapes, `mcmeta/web/` serves HTTP (MCP, REST, OAuth),
`mcmeta/safety/` holds the duplicate guard and audit log. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE). Not affiliated with Meta. Facebook and Instagram are trademarks of Meta Platforms, Inc.
