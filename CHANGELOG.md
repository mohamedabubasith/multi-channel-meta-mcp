# Changelog

## 0.1.2 - 2026-12-12

- `MCMETA_LOGIN=instagram`: Meta's Unified login (Instagram accounts without a Facebook Page, a business token that
  does not expire, accounts from /me/assigned_instagram_accounts); Facebook tools are hidden in this mode.
  `MCMETA_LOGIN=facebook` stays the default.
- Secrets no longer appear in the server log; app settings are trimmed of stray spaces.

## 0.1.1 - 2026-12-12

- Sign in Pages on the server itself: `/auth/meta` (server password, then Facebook) with an https redirect
  (`<MCMETA_PUBLIC_URL>/auth/meta/callback`). Meta no longer accepts http redirect URIs.
- Docs: Instagram-only permissions.

## 0.1.0 - 2026-12-12

First release.

- Instagram: `ig_publish` (Reel, photo, carousel, story; videos by resumable upload from a file or URL),
  `ig_publish_resume`, `ig_publishing_limit`, `ig_media_list`.
- Facebook Pages: `fb_publish` (Reel, video, photo, text/link; now or scheduled), `fb_publish_status`,
  `fb_posts_list`.
- `meta_accounts_list`; `mcmeta auth add|list|remove|export|import` with Facebook Login on a localhost callback;
  Page tokens in the OS keychain.
- Duplicate guard per platform (exact file and re-encoded copies), daily cap per account, audit log.
- MCP over stdio and Streamable HTTP, REST API (`MCMETA_SERVE=mcp|api|both`, `{data, meta}`, RFC 9457 errors),
  claude.ai connector login (OAuth 2.1).
