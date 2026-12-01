# TikTok Video Posting — Complete Setup, Permissions & Auth README

Complete guide for connecting TikTok OAuth 2.0 and publishing videos via the **TikTok Content Posting API v2** using your active domain:

- **Active ngrok Domain**: `https://excavate-slouching-zebra.ngrok-free.dev`
- **Production Domain**: `https://feedbridge.tech`

---

## 1. Permissions (Scopes) & Products Required on TikTok Developer Website

Open **[TikTok for Developers](https://developers.tiktok.com/) → Manage apps → Your App**.

### A. Products to Add
Enable both products in your TikTok Developer App:
1. **Login Kit** *(required for OAuth 2.0 user sign-in and access tokens)*
   - Platform: **Web**
   - **Redirect URI** (must match `.env` character-for-character):
     ```text
     https://excavate-slouching-zebra.ngrok-free.dev/auth/tiktok/callback
     ```
     *(When switching to your custom domain, use `https://feedbridge.tech/auth/tiktok/callback`.)*
2. **Content Posting API** *(required to upload & publish videos)*
   - Enable **Direct Post** (publishes directly to the TikTok profile)
   - Enable **Share / Inbox Drafts** (optional fallback to send videos to TikTok Drafts/Inbox)

### B. Exact Scopes (Permissions) to Select
Under **Scopes**, request and enable these permissions:

| Scope | Required? | Product | What It Allows |
| :--- | :--- | :--- | :--- |
| **`user.info.basic`** | **Required** | Login Kit | Reads `open_id`, `union_id`, `display_name`, and `avatar_url` when connecting an account. |
| **`video.publish`** | **Required (Direct Post)** | Content Posting API | Publishes videos directly to the creator's TikTok feed (`/v2/post/publish/video/init/`). |
| **`video.upload`** | **Recommended** | Content Posting API | Uploads videos as drafts to the user's TikTok Inbox (`/v2/post/publish/inbox/video/init/`). Used automatically as a fallback if `video.publish` is not yet approved. |
| `user.info.profile` | Optional | Login Kit | Also fetches `@username` handle (if omitted, FeedBridge safely stores `open_id` as the handle). |

### C. App Details & Legal URLs
Fill these in **App details** on the TikTok Developer Portal:
- **App Icon**: `1024×1024` PNG
- **Terms of Service URL**: `https://excavate-slouching-zebra.ngrok-free.dev/terms/`
- **Privacy Policy URL**: `https://excavate-slouching-zebra.ngrok-free.dev/privacy-policy/`

---

## 2. `.env` Configuration (Current ngrok Setup)

Your [`.env`](.env) is configured for `https://excavate-slouching-zebra.ngrok-free.dev`:

```env
TIKTOK_CLIENT_KEY="your_tiktok_client_key"
TIKTOK_CLIENT_SECRET="your_tiktok_client_secret"
TIKTOK_REDIRECT_URI="https://excavate-slouching-zebra.ngrok-free.dev/auth/tiktok/callback"
TIKTOK_SCOPES="user.info.basic,video.upload,video.publish"
APP_DOMAIN="https://excavate-slouching-zebra.ngrok-free.dev"
```

> **Important (Sandbox vs Production Keys):**
> - In TikTok Developer Portal, **Sandbox** gives you a **separate Sandbox Client Key & Sandbox Client Secret** from your Production app.
> - Before App Review is approved, copy the **Sandbox** Client Key & Client Secret into `.env`, and add your TikTok test account under **Sandbox → Target Users**.
> - In Sandbox mode, TikTok forces Direct Post videos to `SELF_ONLY` (Private / Only Me). FeedBridge automatically handles this so test posts succeed.

---

## 3. Complete OAuth 2.0 Auth Flow in This Project

How authentication works end-to-end in [scheduler/services/tiktok_api.py](scheduler/services/tiktok_api.py) and [scheduler/views.py](scheduler/views.py):

1. **Start Login (`GET /accounts/tiktok/login/`)**:
   - Generates a CSRF `state` token and stores it in `request.session['tiktok_oauth_state']`.
   - Redirects the user to TikTok OAuth v2:
     `https://www.tiktok.com/v2/auth/authorize/?client_key=...&scope=user.info.basic,video.upload,video.publish&response_type=code&redirect_uri=...&state=...`
2. **TikTok Consent Screen**:
   - User logs into TikTok and approves the requested scopes.
   - TikTok redirects back to `/auth/tiktok/callback?code=...&state=...`.
3. **Callback & Token Exchange (`GET /auth/tiktok/callback`)**:
   - Validates `state` against the session.
   - Exchanges `code` at `POST https://open.tiktokapis.com/v2/oauth/token/` (`grant_type=authorization_code`) for `access_token`, `refresh_token`, `expires_in`, and `open_id`.
   - Calls `GET https://open.tiktokapis.com/v2/user/info/?fields=open_id,union_id,avatar_url,display_name` with `Authorization: Bearer <access_token>`.
   - Saves or updates the `TikTokAccount` record in SQLite (`db.sqlite3`).
4. **Automatic Token Refresh**:
   - Before every upload (`ensure_valid_token`) and in the daily scheduler (`auto_refresh_all_tokens`), expired tokens are automatically refreshed via `POST https://open.tiktokapis.com/v2/oauth/token/` (`grant_type=refresh_token`).

---

## 4. How Video Posting Works (`process_scheduled_posts`)

When a scheduled TikTok post is due in [scheduler/tasks.py](scheduler/tasks.py):
1. **Local Video Upload (`FILE_UPLOAD`)** *(Recommended for ngrok & local dev)*:
   - Calls `POST https://open.tiktokapis.com/v2/post/publish/creator_info/query/` to check allowed privacy levels (`PUBLIC_TO_EVERYONE` or `SELF_ONLY`).
   - Calls `POST https://open.tiktokapis.com/v2/post/publish/video/init/` with `source: "FILE_UPLOAD"`, `video_size`, `chunk_size`, `total_chunk_count`.
   - Uploads video chunks via `PUT` to TikTok's pre-signed `upload_url` with `Content-Range` headers.
   - Works without needing URL domain verification.
2. **Remote URL Pull (`PULL_FROM_URL`)**:
   - Used if only `media_url` (public `https://...`) is provided. Requires domain/URL verification in TikTok Developer Portal → Content Posting API → URL properties.
3. **Status Verification**:
   - Polls `POST https://open.tiktokapis.com/v2/post/publish/status/fetch/` until `PUBLISH_COMPLETE` or `SEND_TO_USER_INBOX`.

---

## 5. Step-by-Step Local Run Commands

1. **Start ngrok** pointing to port `8000`:
   ```powershell
   ngrok http --url=excavate-slouching-zebra.ngrok-free.dev 8000
   ```
   *(Or `ngrok http 8000` if using an ephemeral URL.)*
2. **Start Django** in another terminal:
   ```powershell
   .\venv\Scripts\activate
   python manage.py runserver
   ```
3. **Connect TikTok**:
   - Open `https://excavate-slouching-zebra.ngrok-free.dev/accounts/tiktok/connect/`
   - Click **Continue with TikTok OAuth 2.0**
   - Schedule a vertical MP4 video in `/posts/create/`

---

## 6. App Review Demo Video Shoot & Production Video Specs

### App Review Demo Video (To Unlock Public Production Posting)
Record one continuous `1080p` screen capture (1–3 minutes, MP4/MOV):
1. Show your browser URL bar at `https://excavate-slouching-zebra.ngrok-free.dev` (or `https://feedbridge.tech`) and log in.
2. Click **Accounts → Connect TikTok → Continue with TikTok OAuth 2.0**, clearly showing the TikTok consent screen and scopes (`user.info.basic`, `video.upload`, `video.publish`).
3. Authorize and return to FeedBridge showing the connected TikTok account.
4. Upload an MP4 video in **Studio / Create Post**, schedule it for TikTok, show the status become **PUBLISHED**, and open TikTok to show the published video.

### Creator Video Shoot & Export Specs
- **Aspect Ratio**: `9:16` vertical (`1080 × 1920 px`)
- **Format / Codecs**: `MP4` (H.264 video + AAC audio), `30fps` or `60fps`
- **Duration**: `3s – 10 min` (recommended: `15–45s`), file size `< 250 MB` recommended (API max `4 GB`)
- **Safe Zone**: Keep faces and burned-in captions in the center `60%` (avoid bottom `25%` and right `15%`).
