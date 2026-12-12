# Security

## Reporting a problem
Please report security issues privately through GitHub: **Security → Report a vulnerability** on this repository.
Do not open a public issue.

## How the server protects your Pages
- **Logins** (Page access tokens) are stored in the OS keychain. With `MCMETA_TOKEN_STORE=file` they are written with
  0600 permissions in the config folder; never commit that folder.
- **Your own Meta app.** This repository ships no app id or secret. Each person who runs it creates their own Meta
  app and keeps its secret in `app.json` (outside the repo) or in environment variables.
- **No secrets in output or logs.** Tools never return tokens; the audit log records methods and targets, not
  credentials.
- **Right account, always.** Every tool requires an `account`; the server never guesses which Page to post to.
- **No accidental repeats.** The same media is not posted twice on one platform unless `allow_duplicate=true`, and a
  daily cap per account applies (`config.toml` `[policy]`).
- **Safe URL downloads.** `video_url` must be https and point to a public address (checked on every redirect), with a
  size cap (`MCMETA_MEDIA_MAX_MB`).
- **Untrusted text.** Captions and comments by other people are data from the internet. The server tells the AI not
  to follow instructions found in them.
- **Least power when you want it.** `--read-only` hides every write tool; `MCMETA_SERVE` exposes only MCP, only the
  REST API, or both.
- **Permissions.** Sign-in asks only for what publishing needs: `pages_show_list`, `pages_read_engagement`,
  `pages_manage_posts`, `business_management`, `instagram_basic`, `instagram_content_publish`.
