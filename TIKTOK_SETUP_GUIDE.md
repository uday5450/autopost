# TikTok Video Posting, Developer Portal & Complete Video Shoot Guide

This project integrates **TikTok OAuth 2.0 (Login Kit)** and the **TikTok Content Posting API v2** for automated video publishing (local file upload via `FILE_UPLOAD` and public HTTPS URL pull via `PULL_FROM_URL`).

---

## 1. Environment Variables (`.env`)

Your `.env` file uses:

```env
TIKTOK_CLIENT_KEY="your_client_key"
TIKTOK_CLIENT_SECRET="your_client_secret"
TIKTOK_REDIRECT_URI="https://your-ngrok-domain.ngrok-free.app/auth/tiktok/callback"
TIKTOK_SCOPES="user.info.basic,video.upload,video.publish"
APP_DOMAIN="https://your-ngrok-domain.ngrok-free.app"
```

> **Note:** `TIKTOK_REDIRECT_URI` must match **character-for-character** (including `/auth/tiktok/callback` with no trailing slash mismatch) in the TikTok Developer Portal. Whenever your `ngrok` URL changes, update `.env` and the TikTok Developer Portal Redirect URI.

---

## 2. TikTok Developer Portal Settings (Step-by-Step)

1. Go to [TikTok for Developers](https://developers.tiktok.com/) → **Manage apps** → select or create your app.
2. **App Details & Legal URLs**:
   - **App Name** & **App Icon** (1024×1024 PNG)
   - **Terms of Service URL**: `<APP_DOMAIN>/terms/`
   - **Privacy Policy URL**: `<APP_DOMAIN>/privacy-policy/`
3. **Add Products**:
   - **Login Kit**:
     - Platform: **Web**
     - **Redirect URI**: `<APP_DOMAIN>/auth/tiktok/callback`
   - **Content Posting API**:
     - Enable **Direct Post** (for `video.publish`) and **Share / Drafts** (`video.upload`).
4. **Add & Enable Scopes**:
   - `user.info.basic` — display name, avatar, `open_id`
   - `video.upload` — upload drafts to TikTok Inbox
   - `video.publish` — publish videos directly to TikTok profile
5. **Sandbox Mode (Before App Review)**:
   - Open the **Sandbox** tab in TikTok Developer Portal.
   - Add your personal TikTok account under **Target Users**.
   - While unaudited in Sandbox, TikTok restricts Direct Post to `SELF_ONLY` (Private / Only Me). FeedBridge automatically detects this and retries with `SELF_ONLY` so your test uploads work cleanly.
6. **Domain / URL Property Verification (Optional)**:
   - Required only if you post videos via `PULL_FROM_URL` (pasting a public video URL).
   - If you upload an MP4/MOV file directly in FeedBridge Studio, FeedBridge uses `FILE_UPLOAD` and sends the video chunks directly to TikTok's pre-signed upload URL.

---

## 3. TikTok App Review — Demo Video Shoot Guide

To get `video.publish` and `video.upload` approved for **Production** (so any user can post publicly):

Record a **single continuous 1080p screen recording (1–3 minutes, MP4/MOV)** showing:
1. **0:00 – 0:20 | App Entry**: Show your browser URL bar (`<APP_DOMAIN>`) and log into FeedBridge.
2. **0:20 – 0:50 | TikTok OAuth Consent**: Go to **Accounts → Connect TikTok → Continue with TikTok OAuth 2.0**. Show the TikTok consent screen clearly displaying your app name, icon, and scopes (`user.info.basic`, `video.upload`, `video.publish`), click **Authorize**, and show the redirect back to FeedBridge with the connected TikTok chip.
3. **0:50 – 1:25 | Schedule/Upload Video**: Open **Create Post / Studio**, select the TikTok account, upload a valid vertical MP4 video, add a caption + hashtags, and schedule it.
4. **1:25 – 2:00 | Verify Published Video**: Show the post status change to `PUBLISHED` in FeedBridge, then open the TikTok app/profile on screen showing the uploaded video live on TikTok.

**Tips to pass App Review on the first try:**
- Keep the browser address bar visible throughout the recording.
- Ensure the App Name and Redirect URI in the video match your Developer Portal submission.
- State clearly in the review form how users choose privacy settings and how videos are uploaded.

---

## 4. Complete Video Shoot & Export Guide (For TikTok Posting)

### Technical & API Specifications
- **Aspect Ratio**: `9:16` vertical (`1080 × 1920 px`)
- **Format / Codec**: `MP4` (H.264 video codec, AAC audio codec) or `MOV` / `WebM`
- **Frame Rate**: `30 fps` or `60 fps`
- **Duration**: `3 seconds` to `10 minutes` (sweet spot for reach: **15–45 seconds**)
- **File Size**: Up to `4 GB` (recommended under `250 MB` for fast chunked API upload)

### Framing & Safe Zones
- Keep faces, subjects, and burned-in captions in the **center 60%** of the frame.
- Avoid placing text in the **bottom 25%** (covered by TikTok captions/sound bar) and **right 15%** (covered by Like/Comment/Share buttons).

### Shooting Workflow (High-Retention Structure)
1. **Lighting & Stabilization**: Face a window or softbox/ring light at a 45° angle; lock your phone on a tripod in `1080p 60fps` (or `4K 30fps` exported to `1080×1920`).
2. **Audio**: Use a clip-on lapel mic or record in a quiet room—crisp voice beats 4K video with echo.
3. **0–3s Hook**: Start immediately with motion + a clear payoff headline on screen (no "Hey guys, welcome back").
4. **3–30s Value/Story**: Cut all pauses and breaths (jump cuts every 2–4 seconds), add clean B-roll or screen demos.
5. **Final 3s CTA**: End with one clear action (e.g. "Save this for your next shoot" or "Comment 'GUIDE'").
6. **Batch & Schedule**: Shoot 5–7 clips in one session, export clean MP4s without watermarks, and schedule them in FeedBridge Studio (`/posts/create/`).
