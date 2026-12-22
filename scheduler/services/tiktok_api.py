"""
TikTok API Service — OAuth 2.0 & Content Posting API v2.

Supports:
1. OAuth 2.0 authorization URL generation & code-for-token exchange
2. Automatic refresh token rotation before expiry
3. Fetching authenticated TikTok creator profile info
4. Publishing videos via Content Posting API v2:
   - Direct Post (/v2/post/publish/video/init/) with FILE_UPLOAD or PULL_FROM_URL
   - Automatic creator_info privacy_level detection (with SELF_ONLY fallback for Sandbox)
   - Draft / Inbox fallback (/v2/post/publish/inbox/video/init/) if only video.upload is approved
   - Publish status verification (/v2/post/publish/status/fetch/)
"""

import logging
import mimetypes
import os
import time
from datetime import timedelta
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

TIKTOK_AUTH_BASE = "https://www.tiktok.com/v2/auth/authorize/"
TIKTOK_API_BASE = "https://open.tiktokapis.com/v2"
SINGLE_CHUNK_MAX_BYTES = 64 * 1024 * 1024  # 64 MB
DEFAULT_CHUNK_SIZE = 10 * 1024 * 1024      # 10 MB


def is_tiktok_configured():
    """Return True if TikTok Developer credentials are set in environment/settings."""
    return bool(
        getattr(settings, "TIKTOK_CLIENT_KEY", "").strip()
        and getattr(settings, "TIKTOK_CLIENT_SECRET", "").strip()
        and getattr(settings, "TIKTOK_REDIRECT_URI", "").strip()
    )


def build_authorization_url(state, redirect_uri=None):
    """Build the TikTok Login Kit / OAuth 2.0 authorization URL."""
    client_key = getattr(settings, "TIKTOK_CLIENT_KEY", "").strip()
    scopes = getattr(settings, "TIKTOK_SCOPES", "user.info.basic,video.upload,video.publish").strip()
    callback_uri = (redirect_uri or getattr(settings, "TIKTOK_REDIRECT_URI", "")).strip()

    params = {
        "client_key": client_key,
        "scope": scopes,
        "response_type": "code",
        "redirect_uri": callback_uri,
        "state": state,
    }
    return f"{TIKTOK_AUTH_BASE}?{urlencode(params)}"


def exchange_code_for_token(code, redirect_uri=None):
    """Exchange an OAuth authorization code for access and refresh tokens."""
    client_key = getattr(settings, "TIKTOK_CLIENT_KEY", "").strip()
    client_secret = getattr(settings, "TIKTOK_CLIENT_SECRET", "").strip()
    callback_uri = (redirect_uri or getattr(settings, "TIKTOK_REDIRECT_URI", "")).strip()

    if not client_key or not client_secret:
        return {"success": False, "error": "TIKTOK_CLIENT_KEY or TIKTOK_CLIENT_SECRET is missing in .env."}

    url = f"{TIKTOK_API_BASE}/oauth/token/"
    payload = {
        "client_key": client_key,
        "client_secret": client_secret,
        "code": code,
        "grant_type": "authorization_code",
        "redirect_uri": callback_uri,
    }
    headers = {"Content-Type": "application/x-www-form-urlencoded"}

    try:
        resp = requests.post(url, data=payload, headers=headers, timeout=20)
        data = resp.json() if resp.content else {}

        if resp.status_code == 200 and data.get("access_token"):
            expires_in = int(data.get("expires_in", 86400))
            return {
                "success": True,
                "access_token": data["access_token"],
                "refresh_token": data.get("refresh_token", ""),
                "expires_in": expires_in,
                "expires_at": timezone.now() + timedelta(seconds=expires_in),
                "open_id": data.get("open_id", ""),
                "scope": data.get("scope", ""),
            }

        err_msg = data.get("error_description") or data.get("error") or f"HTTP {resp.status_code}: {resp.text}"
        logger.error(f"TikTok token exchange failed: {err_msg}")
        return {"success": False, "error": err_msg}
    except Exception as e:
        logger.exception(f"TikTok token exchange request error: {e}")
        return {"success": False, "error": str(e)}


def refresh_access_token(tiktok_account):
    """Refresh an expired or expiring TikTok OAuth access token."""
    if not tiktok_account.refresh_token or tiktok_account.refresh_token.startswith("mock_"):
        return {"success": False, "error": "No live refresh token available. Please reconnect TikTok."}

    client_key = getattr(settings, "TIKTOK_CLIENT_KEY", "").strip()
    client_secret = getattr(settings, "TIKTOK_CLIENT_SECRET", "").strip()

    url = f"{TIKTOK_API_BASE}/oauth/token/"
    payload = {
        "client_key": client_key,
        "client_secret": client_secret,
        "grant_type": "refresh_token",
        "refresh_token": tiktok_account.refresh_token,
    }
    headers = {"Content-Type": "application/x-www-form-urlencoded"}

    try:
        resp = requests.post(url, data=payload, headers=headers, timeout=20)
        data = resp.json() if resp.content else {}

        if resp.status_code == 200 and data.get("access_token"):
            expires_in = int(data.get("expires_in", 86400))
            tiktok_account.access_token = data["access_token"]
            if data.get("refresh_token"):
                tiktok_account.refresh_token = data["refresh_token"]
            tiktok_account.token_expires_at = timezone.now() + timedelta(seconds=expires_in)
            tiktok_account.save(update_fields=["access_token", "refresh_token", "token_expires_at", "updated_at"])
            logger.info(f"Refreshed TikTok token for {tiktok_account.name}")
            return {"success": True, "access_token": tiktok_account.access_token}

        err_msg = data.get("error_description") or data.get("error") or f"HTTP {resp.status_code}"
        logger.error(f"TikTok token refresh failed for {tiktok_account.name}: {err_msg}")
        return {"success": False, "error": err_msg}
    except Exception as e:
        logger.exception(f"TikTok token refresh error: {e}")
        return {"success": False, "error": str(e)}


def ensure_valid_token(tiktok_account):
    """Refresh the TikTok access token if expired or expiring within 5 minutes."""
    if not tiktok_account.access_token:
        return {"success": False, "error": "TikTok access token is missing."}

    if tiktok_account.access_token.startswith("mock_"):
        return {"success": True, "is_mock": True}

    if tiktok_account.token_expires_at and tiktok_account.token_expires_at <= timezone.now() + timedelta(minutes=5):
        if tiktok_account.refresh_token:
            return refresh_access_token(tiktok_account)
        return {"success": False, "error": "TikTok access token expired and no refresh token is stored."}

    return {"success": True, "access_token": tiktok_account.access_token, "is_mock": False}


def get_user_info(access_token):
    """Fetch TikTok user display_name, avatar_url, open_id, and optional username."""
    headers = {"Authorization": f"Bearer {access_token}"}
    scopes = getattr(settings, "TIKTOK_SCOPES", "user.info.basic")
    fields = "open_id,union_id,avatar_url,display_name"
    if "user.info.profile" in scopes:
        fields += ",username"

    url = f"{TIKTOK_API_BASE}/user/info/"
    try:
        resp = requests.get(url, headers=headers, params={"fields": fields}, timeout=15)
        data = resp.json() if resp.content else {}
        err = data.get("error", {})

        if resp.status_code == 200 and err.get("code") in (None, "ok"):
            user_data = data.get("data", {}).get("user", {})
            open_id = user_data.get("open_id", "")
            display_name = user_data.get("display_name") or user_data.get("username") or "TikTok Creator"
            username = user_data.get("username") or open_id
            return {
                "success": True,
                "open_id": open_id,
                "display_name": display_name,
                "username": username,
                "avatar_url": user_data.get("avatar_url", ""),
            }

        err_msg = err.get("message") or f"HTTP {resp.status_code}: {resp.text}"
        return {"success": False, "error": err_msg}
    except Exception as e:
        logger.exception(f"TikTok user info error: {e}")
        return {"success": False, "error": str(e)}


def query_creator_info(access_token):
    """Query TikTok creator info to determine allowed privacy levels and max video duration."""
    url = f"{TIKTOK_API_BASE}/post/publish/creator_info/query/"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json; charset=UTF-8",
    }
    try:
        resp = requests.post(url, headers=headers, json={}, timeout=15)
        data = resp.json() if resp.content else {}
        err = data.get("error", {})
        if resp.status_code == 200 and err.get("code") in (None, "ok"):
            return {"success": True, "data": data.get("data", {})}
        return {"success": False, "error": err.get("message") or resp.text}
    except Exception as e:
        return {"success": False, "error": str(e)}


def _upload_file_chunks(upload_url, file_path):
    """Upload a local video file to TikTok's pre-signed upload_url via PUT."""
    total_size = os.path.getsize(file_path)
    mime_type, _ = mimetypes.guess_type(file_path)
    if not mime_type or not mime_type.startswith("video/"):
        mime_type = "video/mp4"

    chunk_size = total_size if total_size <= SINGLE_CHUNK_MAX_BYTES else DEFAULT_CHUNK_SIZE
    total_chunk_count = 1 if total_size <= SINGLE_CHUNK_MAX_BYTES else (total_size // chunk_size)

    with open(file_path, "rb") as f:
        start = 0
        for chunk_index in range(total_chunk_count):
            # Final chunk absorbs any trailing bytes (< chunk_size) per TikTok Content Posting v2 spec
            end = total_size if chunk_index == total_chunk_count - 1 else (start + chunk_size)
            f.seek(start)
            chunk = f.read(end - start)
            headers = {
                "Content-Type": mime_type,
                "Content-Length": str(len(chunk)),
                "Content-Range": f"bytes {start}-{end - 1}/{total_size}",
            }
            resp = requests.put(upload_url, headers=headers, data=chunk, timeout=180)
            if resp.status_code not in (200, 201, 206):
                return {
                    "success": False,
                    "error": f"TikTok chunk upload failed ({resp.status_code}): {resp.text}",
                }
            start = end

    return {"success": True}


def fetch_publish_status(tiktok_account, publish_id):
    """Query TikTok's /v2/post/publish/status/fetch/ for a given publish_id."""
    if not publish_id:
        return {"success": False, "error": "No TikTok publish_id stored for this post."}

    token_check = ensure_valid_token(tiktok_account)
    if not token_check.get("success"):
        return {"success": False, "error": token_check.get("error", "Invalid TikTok token.")}
    if token_check.get("is_mock"):
        return {"success": True, "status": "MOCK_SIMULATED", "data": {}}

    url = f"{TIKTOK_API_BASE}/post/publish/status/fetch/"
    headers = {
        "Authorization": f"Bearer {tiktok_account.access_token}",
        "Content-Type": "application/json; charset=UTF-8",
    }
    try:
        resp = requests.post(url, headers=headers, json={"publish_id": publish_id}, timeout=15)
        data = resp.json() if resp.content else {}
        err = data.get("error", {})
        if resp.status_code == 200 and err.get("code") in (None, "ok"):
            status_data = data.get("data", {})
            return {
                "success": True,
                "status": status_data.get("status", "UNKNOWN"),
                "data": status_data,
            }
        err_msg = err.get("message") or err.get("code") or f"HTTP {resp.status_code}: {resp.text}"
        return {"success": False, "error": err_msg}
    except Exception as e:
        logger.exception(f"TikTok status fetch error: {e}")
        return {"success": False, "error": str(e)}


def _poll_publish_status(access_token, publish_id, max_attempts=10, delay_seconds=3):
    """Poll TikTok publish status briefly to confirm upload processing result."""
    url = f"{TIKTOK_API_BASE}/post/publish/status/fetch/"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json; charset=UTF-8",
    }

    last_status = "PROCESSING_UPLOAD"
    for _ in range(max_attempts):
        try:
            resp = requests.post(url, headers=headers, json={"publish_id": publish_id}, timeout=15)
            data = resp.json() if resp.content else {}
            err = data.get("error", {})
            if resp.status_code == 200 and err.get("code") in (None, "ok"):
                status_data = data.get("data", {})
                last_status = status_data.get("status", last_status)
                if last_status in ("PUBLISH_COMPLETE", "SEND_TO_USER_INBOX"):
                    return {"success": True, "status": last_status, "data": status_data}
                if last_status == "FAILED":
                    return {
                        "success": False,
                        "status": last_status,
                        "error": status_data.get("fail_reason", "TikTok publish failed."),
                    }
        except Exception as e:
            logger.warning(f"TikTok status poll warning: {e}")
        time.sleep(delay_seconds)

    # Processing can take longer for large videos; treat queued processing as accepted.
    return {"success": True, "status": last_status}


def publish_video(tiktok_account, caption="", video_file_path=None, video_url=None, privacy_level=None):
    """
    Publish or send-to-inbox a video to TikTok using Content Posting API v2.

    Supports local video files (FILE_UPLOAD) and public HTTPS URLs (PULL_FROM_URL).
    Automatically falls back to SELF_ONLY in Sandbox mode or inbox draft upload if
    only video.upload scope is approved.
    """
    token_check = ensure_valid_token(tiktok_account)
    if not token_check.get("success"):
        return {"success": False, "error": token_check.get("error", "Invalid TikTok token.")}

    has_local_file = bool(video_file_path and os.path.isfile(video_file_path))
    clean_url = (video_url or "").strip()

    if not has_local_file and not clean_url:
        return {"success": False, "error": "A video file or public video URL is required for TikTok posting."}

    if not has_local_file and ("127.0.0.1" in clean_url or "localhost" in clean_url):
        return {
            "success": False,
            "error": (
                "TikTok cannot pull videos from localhost. Upload the video file directly "
                "or provide a public HTTPS URL (e.g. via ngrok or cloud storage)."
            ),
        }

    access_token = tiktok_account.access_token

    # Determine allowed privacy level from creator_info (defaults to PUBLIC_TO_EVERYONE for Production)
    allowed_privacies = ("PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "FOLLOWER_OF_CREATOR", "SELF_ONLY")
    requested_privacy = privacy_level if privacy_level in allowed_privacies else None

    creator_info = query_creator_info(access_token)
    options = creator_info.get("data", {}).get("privacy_level_options", []) if creator_info.get("success") else []

    privacy_note = ""
    if requested_privacy and (not options or requested_privacy in options):
        chosen_privacy = requested_privacy
    elif options:
        for candidate in ("PUBLIC_TO_EVERYONE", "FOLLOWER_OF_CREATOR", "MUTUAL_FOLLOW_FRIENDS", "SELF_ONLY"):
            if candidate in options:
                chosen_privacy = candidate
                break
        else:
            chosen_privacy = "PUBLIC_TO_EVERYONE"
        if chosen_privacy != (requested_privacy or "PUBLIC_TO_EVERYONE"):
            privacy_note = (
                f"TikTok creator_info limited privacy options to {options}. "
                "Ensure your TikTok profile is set to Public (not Private account) in the TikTok app."
            )
            logger.warning(privacy_note)
    else:
        chosen_privacy = requested_privacy or "PUBLIC_TO_EVERYONE"

    actual_privacy = chosen_privacy

    # Build source_info
    if has_local_file:
        video_size = os.path.getsize(video_file_path)
        chunk_size = video_size if video_size <= SINGLE_CHUNK_MAX_BYTES else DEFAULT_CHUNK_SIZE
        total_chunk_count = 1 if video_size <= SINGLE_CHUNK_MAX_BYTES else (video_size // chunk_size)
        source_info = {
            "source": "FILE_UPLOAD",
            "video_size": video_size,
            "chunk_size": chunk_size,
            "total_chunk_count": total_chunk_count,
        }
    else:
        source_info = {
            "source": "PULL_FROM_URL",
            "video_url": clean_url,
        }

    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json; charset=UTF-8",
    }

    def _init_direct_post(privacy):
        payload = {
            "post_info": {
                "title": (caption or "Posted via FeedBridge")[:2200],
                "privacy_level": privacy,
                "disable_duet": False,
                "disable_comment": False,
                "disable_stitch": False,
            },
            "source_info": source_info,
        }
        return requests.post(f"{TIKTOK_API_BASE}/post/publish/video/init/", headers=headers, json=payload, timeout=30)

    def _init_inbox_upload():
        payload = {"source_info": source_info}
        return requests.post(f"{TIKTOK_API_BASE}/post/publish/inbox/video/init/", headers=headers, json=payload, timeout=30)

    try:
        resp = _init_direct_post(chosen_privacy)
        data = resp.json() if resp.content else {}
        err = data.get("error", {})
        err_code = err.get("code", "")

        # Reactive token refresh if TikTok rejects the current access token
        if (resp.status_code == 401 or err_code == "access_token_invalid") and tiktok_account.refresh_token:
            logger.info(f"TikTok access token invalid/expired for {tiktok_account.name}; refreshing and retrying.")
            refreshed = refresh_access_token(tiktok_account)
            if refreshed.get("success"):
                access_token = refreshed["access_token"]
                headers["Authorization"] = f"Bearer {access_token}"
                resp = _init_direct_post(chosen_privacy)
                data = resp.json() if resp.content else {}
                err = data.get("error", {})
                err_code = err.get("code", "")
            else:
                return {"success": False, "error": f"TikTok token refresh failed: {refreshed.get('error')}"}

        # Sandbox / unaudited apps can only post as SELF_ONLY
        if err_code == "unaudited_client_can_only_post_to_private_accounts" and chosen_privacy != "SELF_ONLY":
            privacy_note = (
                "TikTok returned 'unaudited_client_can_only_post_to_private_accounts': "
                "Direct Post is still treated as unaudited/Sandbox for this token or app. "
                "Reconnect TikTok to get a fresh Production token and verify Content Posting API → Direct Post audit is approved."
            )
            logger.warning(privacy_note)
            actual_privacy = "SELF_ONLY"
            resp = _init_direct_post("SELF_ONLY")
            data = resp.json() if resp.content else {}
            err = data.get("error", {})
            err_code = err.get("code", "")

        # Fallback to Draft/Inbox upload if Direct Post scope isn't authorized yet,
        # or if the target TikTok profile is Public while the app is unaudited/Sandbox.
        publish_mode = "direct"
        if err_code in (
            "scope_not_authorized",
            "access_token_scope_insufficient",
            "unaudited_client_can_only_post_to_private_accounts",
        ):
            direct_err_detail = err.get("message") or err_code
            privacy_note = (
                f"Direct Post rejected by TikTok ({err_code}: {direct_err_detail}) — "
                "sent to TikTok System Notifications/Inbox instead."
            )
            logger.warning(
                f"Direct Post blocked ({err_code}: {direct_err_detail}); falling back to TikTok Inbox Draft upload."
            )
            inbox_resp = _init_inbox_upload()
            inbox_data = inbox_resp.json() if inbox_resp.content else {}
            inbox_err = inbox_data.get("error", {})
            inbox_code = inbox_err.get("code", "")
            if inbox_resp.status_code == 200 and inbox_code in (None, "ok"):
                resp = inbox_resp
                data = inbox_data
                err = inbox_err
                err_code = inbox_code
                publish_mode = "inbox"
            elif err_code == "unaudited_client_can_only_post_to_private_accounts":
                return {
                    "success": False,
                    "error": (
                        "TikTok Sandbox/unaudited Direct Post requires your TikTok test account to be set to "
                        "'Private account' in the TikTok app (Settings and privacy → Privacy → Private account ON), "
                        "or enable the 'video.upload' scope for Inbox Draft upload."
                    ),
                }
            else:
                resp = inbox_resp
                data = inbox_data
                err = inbox_err
                err_code = inbox_code

        if resp.status_code != 200 or err_code not in (None, "ok"):
            err_msg = err.get("message") or err_code or f"HTTP {resp.status_code}: {resp.text}"
            return {"success": False, "error": f"TikTok init failed: {err_msg}"}

        resp_data = data.get("data", {})
        publish_id = resp_data.get("publish_id", "")
        upload_url = resp_data.get("upload_url", "")

        if has_local_file:
            if not upload_url:
                return {"success": False, "error": "TikTok did not return an upload_url for FILE_UPLOAD."}
            upload_res = _upload_file_chunks(upload_url, video_file_path)
            if not upload_res.get("success"):
                return upload_res

        status_res = _poll_publish_status(access_token, publish_id) if publish_id else {"success": True, "status": "PROCESSING"}
        if not status_res.get("success"):
            return {"success": False, "error": status_res.get("error", "TikTok publishing failed.")}

        profile_handle = tiktok_account.username or ""
        post_url = f"https://www.tiktok.com/@{profile_handle.lstrip('@')}" if profile_handle else "https://www.tiktok.com/"
        return {
            "success": True,
            "publish_id": publish_id,
            "mode": publish_mode,
            "privacy_level": "SELF_ONLY" if publish_mode == "inbox" else actual_privacy,
            "privacy_note": privacy_note,
            "status": status_res.get("status", "PUBLISH_COMPLETE"),
            "post_url": post_url,
        }
    except Exception as e:
        logger.exception(f"Unexpected error publishing to TikTok: {e}")
        return {"success": False, "error": str(e)}
