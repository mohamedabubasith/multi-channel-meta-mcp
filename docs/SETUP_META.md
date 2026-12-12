# Set up your Meta app

Pick one login for the server with `MCMETA_LOGIN`:

- `facebook` (default): Facebook Pages, and Instagram accounts linked to them. Follow sections 1-5 below.
- `instagram`: Meta's Unified login. Instagram professional accounts on their own, no Facebook Page needed; the
  Facebook tools are hidden. Follow [Instagram only: Unified login](#instagram-only-unified-login) at the end.

The server signs in to Facebook with **your own** Meta app. Nobody else's app is involved, and the app only signs in
Pages you manage, so it can stay in development mode: no App Review is needed for your own accounts.

## 1. Before you start

- You are an admin (or have full control) of the Facebook Page.
- For Instagram: the Instagram account is a **professional** account (Business or Creator) and is linked to the
  Page. In the Instagram app: *Settings > Account type and tools > Switch to professional account*, then link it
  from the Page's settings (*Linked accounts > Instagram*).

## 2. Create the app

1. Go to https://developers.facebook.com/apps and choose **Create app**.
2. Use case: **Other**, then app type **Business**. Give it any name (for example "My Pages MCP").
3. In the app dashboard, add the product **Facebook Login for Business** (or **Facebook Login**).
4. Under the login product's **Settings**, add your server's sign-in address to **Valid OAuth Redirect URIs**
   (Meta accepts only https here):
   ```
   https://<your-server>/auth/meta/callback
   ```
   Signing in from a terminal (`mcmeta auth add`, on `http://localhost:8766/callback`) needs no entry: Meta allows
   localhost while the app is in development mode.
5. *App settings > Basic*: copy the **App ID** and **App Secret**.

If your login product asks for a **configuration** (Facebook Login for Business does), create one with these
permissions and copy its id into `MCMETA_LOGIN_CONFIG_ID` or `"config_id"` in `app.json`:
`pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `business_management`, `instagram_basic`,
`instagram_content_publish`. Token type: *User access token*.

## 3. Save the app on your machine

On a server, set `MCMETA_APP_ID` and `MCMETA_APP_SECRET` (and `MCMETA_LOGIN_CONFIG_ID` if you made one) as
secret environment variables instead.

```bash
mkdir -p ~/.config/multi-channel-meta-mcp
cat > ~/.config/multi-channel-meta-mcp/app.json <<'JSON'
{"app_id": "YOUR_APP_ID", "app_secret": "YOUR_APP_SECRET"}
JSON
chmod 600 ~/.config/multi-channel-meta-mcp/app.json
```

Never commit this file. `MCMETA_APP_ID` and `MCMETA_APP_SECRET` work instead of the file.

## 4. Add a Page

On a server (with `MCMETA_PUBLIC_URL` and `MCMETA_HTTP_TOKEN` set): open `https://<your-server>/auth/meta`, type an
alias and the server password (`MCMETA_OAUTH_PASSWORD`, or the HTTP token), and continue to Facebook.

On your own computer:

```bash
mcmeta auth add main
```

A browser opens. Sign in, tick the Page (and its Instagram account) on the "choose what to share" screens, and
accept the permissions. If you manage several Pages, the terminal asks which one; `--page <id or name>` skips the
question. Run it again with another alias for each Page.

The saved Page token does not expire. It stops working only if you change your Facebook password, lose your role on
the Page, or remove the app from your account; then run `mcmeta auth add <alias>` again.

## 5. Check

```bash
mcmeta doctor
mcmeta auth list
```

## Going public with the app (optional)

Development mode is enough for Pages where you (or people you add as app testers) have a role. To let other people
sign in their own Pages through your app, Meta needs Business Verification and App Review for the permissions above.
Most people should not do this: each person can create their own app in a few minutes.

## Limits to know

- Instagram: 100 API posts per account per 24 hours (`ig_publishing_limit`). Reels: MP4/MOV, 3 s to 15 min, up to
  300 MB. Photos: JPEG, from a public URL. Carousels: 2 to 10 items.
- Facebook: Reels 3 to 90 s, vertical. Scheduling: 10 minutes to 30 days ahead.
- Instagram's API can't schedule posts; schedule them from your own tool (cron, n8n) or post now.

## Instagram only

If you only post to Instagram, leave out `pages_manage_posts`. The Page permissions `pages_show_list`,
`pages_read_engagement` and `business_management` stay: they are how the login finds the Instagram account linked
to your Page.

## Instagram only: Unified login

For `MCMETA_LOGIN=instagram`. Meta no longer offers "API setup with Instagram login" to new apps; Unified login
replaces it. It needs a Business portfolio that holds the Instagram account, and a server with an https address.

1. In Meta Business Suite > Settings > Accounts > Instagram accounts, add your Instagram account to the portfolio
   your app is connected to.
2. In your Meta app: **Use cases > Instagram API > Customise > API setup with Unified login**. Create the
   configuration it offers: token type **System-user access token**, asset **Instagram account**, permissions
   `instagram_basic`, `instagram_content_publish`, `instagram_manage_comments`, `instagram_manage_insights`
   (drop the ads and messages ones unless you need them). Copy its **Configuration ID**.
3. Under **Facebook Login for Business > Settings**, make sure `https://<your-server>/auth/meta/callback` is in
   **Valid OAuth Redirect URIs**.
4. On the server set `MCMETA_LOGIN=instagram`, `MCMETA_APP_ID`, `MCMETA_APP_SECRET` and
   `MCMETA_LOGIN_CONFIG_ID` (the Unified login configuration), then restart it.
5. Open `https://<your-server>/auth/meta`, type an alias and the server password, sign in with Facebook and share
   the Instagram account.

The token belongs to your business portfolio and does not expire; removing the app from the portfolio revokes it.
