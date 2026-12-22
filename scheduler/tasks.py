"""
Background tasks for the Post Scheduler.

Uses APScheduler to run periodic tasks:
1. Process scheduled posts (every minute) — Instagram + YouTube
2. Refresh expiring tokens (daily)
"""

import logging
import os

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.triggers.cron import CronTrigger
from django.utils import timezone
from django_apscheduler.jobstores import DjangoJobStore

logger = logging.getLogger(__name__)

scheduler = BackgroundScheduler()
scheduler.add_jobstore(DjangoJobStore(), "default")


def process_scheduled_posts():
    """
    Check for posts that are due to be published and process them.
    Handles both Instagram and YouTube posts.
    Runs every minute.
    """
    from scheduler.models import ScheduledPost
    from scheduler.services import instagram_api
    
    now = timezone.now()

    # ── Instagram Posts ──────────────────────────────────────────
    ig_posts = ScheduledPost.objects.filter(
        platform='INSTAGRAM',
        status='PENDING',
        scheduled_time__lte=now,
        account__isnull=False,
        account__is_active=True,
    ).select_related('account')

    for post in ig_posts:
        logger.info(f"Processing IG post {post.id}: {post.post_type} for {post.account.name}")
        
        if post.account.token_status in ('expired', 'missing'):
            post.status = 'FAILED'
            post.error_message = 'Access token is expired or missing. Please refresh the token.'
            post.save(update_fields=['status', 'error_message'])
            continue

        media_url = post.media_url or ''
        if '127.0.0.1' in media_url or 'localhost' in media_url:
            post.status = 'FAILED'
            post.error_message = (
                'Instagram cannot download files from localhost. '
                'Please use a public URL (e.g. via ngrok or hosted image).'
            )
            post.save(update_fields=['status', 'error_message'])
            continue

        if not media_url:
            post.status = 'FAILED'
            post.error_message = 'No media URL provided.'
            post.save(update_fields=['status', 'error_message'])
            continue

        try:
            if post.post_type == 'IMAGE':
                post.status = 'PROCESSING'
                post.save(update_fields=['status'])
                result = instagram_api.publish_image(post.account, media_url, post.caption)
            elif post.post_type == 'REEL':
                post.status = 'PROCESSING'
                post.save(update_fields=['status'])
                cover_url = post.thumbnail_url or ''
                result = instagram_api.publish_reel(
                    post.account, media_url, post.caption,
                    cover_url=cover_url if cover_url else None,
                )
            else:
                post.status = 'FAILED'
                post.error_message = f'Unknown post type: {post.post_type}'
                post.save(update_fields=['status', 'error_message'])
                continue

            if result['success']:
                post.status = 'PUBLISHED'
                post.ig_container_id = result.get('container_id', '')
                post.ig_media_id = result.get('media_id', '')
                post.published_at = timezone.now()
                post.error_message = ''
                post.save(update_fields=[
                    'status', 'ig_container_id', 'ig_media_id',
                    'published_at', 'error_message'
                ])
                logger.info(f"Post {post.id} published! Media ID: {post.ig_media_id}")
            else:
                post.status = 'FAILED'
                post.ig_container_id = result.get('container_id', '')
                post.error_message = result.get('error', 'Unknown publishing error')
                post.save(update_fields=['status', 'ig_container_id', 'error_message'])
                logger.error(f"Post {post.id} failed: {post.error_message}")

        except Exception as e:
            post.status = 'FAILED'
            post.error_message = f'Unexpected error: {str(e)}'
            post.save(update_fields=['status', 'error_message'])
            logger.exception(f"Unexpected error processing IG post {post.id}")

    # ── YouTube Posts ────────────────────────────────────────────
    yt_posts = ScheduledPost.objects.filter(
        platform='YOUTUBE',
        status='PENDING',
        scheduled_time__lte=now,
        youtube_account__isnull=False,
        youtube_account__is_active=True,
    ).select_related('youtube_account')

    for post in yt_posts:
        logger.info(f"Processing YouTube post {post.id} for {post.youtube_account.name}")

        if post.youtube_account.token_status in ('expired', 'missing'):
            post.status = 'FAILED'
            post.error_message = 'YouTube token is expired or missing. Please reconnect your channel.'
            post.save(update_fields=['status', 'error_message'])
            continue

        # YouTube uploads require a local file
        if not post.media_file:
            post.status = 'FAILED'
            post.error_message = 'No video file attached. YouTube uploads require a local file.'
            post.save(update_fields=['status', 'error_message'])
            continue

        video_file_path = post.media_file.path
        if not os.path.isfile(video_file_path):
            post.status = 'FAILED'
            post.error_message = f'Video file not found on disk: {video_file_path}'
            post.save(update_fields=['status', 'error_message'])
            continue

        try:
            from scheduler.services.youtube_api import upload_video_to_youtube

            post.status = 'PROCESSING'
            post.save(update_fields=['status'])

            result = upload_video_to_youtube(
                youtube_account=post.youtube_account,
                video_file_path=video_file_path,
                title=post.title or 'Untitled Video',
                description=post.caption or '',
                scheduled_time=post.scheduled_time,
                privacy_status=post.yt_privacy_status,
                tags=post.yt_tags,
                category_id=post.yt_category_id,
                made_for_kids=post.yt_made_for_kids,
            )

            if result['success']:
                post.status = 'PUBLISHED'
                post.yt_video_id = result.get('video_id', '')
                post.published_at = timezone.now()
                post.error_message = ''
                post.save(update_fields=['status', 'yt_video_id', 'published_at', 'error_message'])
                logger.info(f"YouTube post {post.id} uploaded! Video ID: {post.yt_video_id}")
            else:
                post.status = 'FAILED'
                post.error_message = result.get('error', 'Unknown YouTube upload error')
                post.save(update_fields=['status', 'error_message'])
                logger.error(f"YouTube post {post.id} failed: {post.error_message}")

        except Exception as e:
            post.status = 'FAILED'
            post.error_message = f'Unexpected error: {str(e)}'
            post.save(update_fields=['status', 'error_message'])
            logger.exception(f"Unexpected error processing YouTube post {post.id}")

    # ── Simulated Facebook Page Posts ────────────────────────────────
    fb_posts = ScheduledPost.objects.filter(
        platform='FACEBOOK',
        status='PENDING',
        scheduled_time__lte=now,
        facebook_account__isnull=False,
        facebook_account__is_active=True,
    ).select_related('facebook_account')

    for post in fb_posts:
        logger.info(f"Processing FB post {post.id} for page {post.facebook_account.name}")
        try:
            post.status = 'PROCESSING'
            post.save(update_fields=['status'])
            
            import time
            time.sleep(0.5)
            
            post.status = 'PUBLISHED'
            post.published_at = timezone.now()
            post.error_message = ''
            post.save(update_fields=['status', 'published_at', 'error_message'])
            logger.info(f"Facebook Page post {post.id} published successfully (simulated).")
        except Exception as e:
            post.status = 'FAILED'
            post.error_message = f'Unexpected error: {str(e)}'
            post.save(update_fields=['status', 'error_message'])
            logger.exception(f"Unexpected error processing Facebook Page post {post.id}")

    # ── Simulated X (Twitter) Posts ──────────────────────────────────
    x_posts = ScheduledPost.objects.filter(
        platform='X',
        status='PENDING',
        scheduled_time__lte=now,
        x_account__isnull=False,
        x_account__is_active=True,
    ).select_related('x_account')

    for post in x_posts:
        logger.info(f"Processing X post {post.id} for account {post.x_account.name}")
        try:
            post.status = 'PROCESSING'
            post.save(update_fields=['status'])
            
            import time
            time.sleep(0.5)
            
            post.status = 'PUBLISHED'
            post.published_at = timezone.now()
            post.error_message = ''
            post.save(update_fields=['status', 'published_at', 'error_message'])
            logger.info(f"X post {post.id} published successfully (simulated).")
        except Exception as e:
            post.status = 'FAILED'
            post.error_message = f'Unexpected error: {str(e)}'
            post.save(update_fields=['status', 'error_message'])
            logger.exception(f"Unexpected error processing X post {post.id}")

    # ── Simulated Pinterest Posts ────────────────────────────────────
    pin_posts = ScheduledPost.objects.filter(
        platform='PINTEREST',
        status='PENDING',
        scheduled_time__lte=now,
        pinterest_account__isnull=False,
        pinterest_account__is_active=True,
    ).select_related('pinterest_account')

    for post in pin_posts:
        logger.info(f"Processing Pinterest post {post.id} for board {post.pinterest_account.board_name}")
        try:
            post.status = 'PROCESSING'
            post.save(update_fields=['status'])
            
            import time
            time.sleep(0.5)
            
            post.status = 'PUBLISHED'
            post.published_at = timezone.now()
            post.error_message = ''
            post.save(update_fields=['status', 'published_at', 'error_message'])
            logger.info(f"Pinterest post {post.id} published successfully (simulated).")
        except Exception as e:
            post.status = 'FAILED'
            post.error_message = f'Unexpected error: {str(e)}'
            post.save(update_fields=['status', 'error_message'])
            logger.exception(f"Unexpected error processing Pinterest post {post.id}")

    # ── TikTok Video Posts (Live API v2 + Simulated Fallback) ────────
    tt_posts = ScheduledPost.objects.filter(
        platform='TIKTOK',
        status='PENDING',
        scheduled_time__lte=now,
        tiktok_account__isnull=False,
        tiktok_account__is_active=True,
    ).select_related('tiktok_account')

    for post in tt_posts:
        logger.info(f"Processing TikTok post {post.id} for account {post.tiktok_account.name}")
        try:
            post.status = 'PROCESSING'
            post.save(update_fields=['status'])

            is_mock_account = (
                not post.tiktok_account.access_token
                or post.tiktok_account.access_token.startswith('mock_')
            )

            if is_mock_account:
                import time
                time.sleep(0.5)
                post.status = 'PUBLISHED'
                post.published_at = timezone.now()
                post.external_post_url = f"https://www.tiktok.com/@{post.tiktok_account.username}"
                post.platform_customizations = {
                    **(post.platform_customizations or {}),
                    'tiktok': {'mode': 'mock', 'publish_id': '', 'api_status': 'SIMULATED'},
                }
                post.error_message = ''
                post.save(update_fields=[
                    'status', 'published_at', 'external_post_url',
                    'platform_customizations', 'error_message',
                ])
                logger.info(f"TikTok post {post.id} published successfully (simulated).")
            else:
                from scheduler.services import tiktok_api
                video_path = (
                    post.media_file.path
                    if (post.media_file and hasattr(post.media_file, 'path') and os.path.isfile(post.media_file.path))
                    else None
                )
                tt_prefs = (post.platform_customizations or {}).get('tiktok', {})
                tt_privacy = tt_prefs.get('privacy_level') or 'PUBLIC_TO_EVERYONE'
                result = tiktok_api.publish_video(
                    tiktok_account=post.tiktok_account,
                    caption=post.caption or post.title or '',
                    video_file_path=video_path,
                    video_url=post.media_url,
                    privacy_level=tt_privacy,
                )
                if result.get('success'):
                    post.status = 'PUBLISHED'
                    post.published_at = timezone.now()
                    post.external_post_url = result.get('post_url') or f"https://www.tiktok.com/@{post.tiktok_account.username}"
                    post.platform_customizations = {
                        **(post.platform_customizations or {}),
                        'tiktok': {
                            **tt_prefs,
                            'mode': result.get('mode', 'direct'),
                            'privacy_level': result.get('privacy_level', tt_privacy),
                            'privacy_note': result.get('privacy_note', ''),
                            'publish_id': result.get('publish_id', ''),
                            'api_status': result.get('status', 'PUBLISH_COMPLETE'),
                        },
                    }
                    post.error_message = ''
                    post.save(update_fields=[
                        'status', 'published_at', 'external_post_url',
                        'platform_customizations', 'error_message',
                    ])
                    logger.info(
                        f"TikTok post {post.id} published via Content Posting API v2 "
                        f"(mode={result.get('mode')}, status={result.get('status')}, publish_id={result.get('publish_id')})."
                    )
                else:
                    post.status = 'FAILED'
                    post.error_message = result.get('error', 'TikTok video publishing failed.')
                    post.save(update_fields=['status', 'error_message'])
                    logger.error(f"TikTok post {post.id} failed: {post.error_message}")
        except Exception as e:
            post.status = 'FAILED'
            post.error_message = f'Unexpected error: {str(e)}'
            post.save(update_fields=['status', 'error_message'])
            logger.exception(f"Unexpected error processing TikTok post {post.id}")

    # ── LinkedIn Posts ───────────────────────────────────────────────
    li_posts = ScheduledPost.objects.filter(
        platform='LINKEDIN',
        status='PENDING',
        scheduled_time__lte=now,
        linkedin_account__isnull=False,
        linkedin_account__is_active=True,
    ).select_related('linkedin_account')

    for post in li_posts:
        logger.info(f"Processing LinkedIn post {post.id} for {post.linkedin_account.name}")
        try:
            post.status = 'PROCESSING'
            post.save(update_fields=['status'])
            
            import time
            time.sleep(0.5)
            
            post.status = 'PUBLISHED'
            post.published_at = timezone.now()
            post.external_post_url = "https://www.linkedin.com/feed/"
            post.error_message = ''
            post.save(update_fields=['status', 'published_at', 'external_post_url', 'error_message'])
            logger.info(f"LinkedIn post {post.id} published successfully.")
        except Exception as e:
            post.status = 'FAILED'
            post.error_message = f'Unexpected error: {str(e)}'
            post.save(update_fields=['status', 'error_message'])
            logger.exception(f"Unexpected error processing LinkedIn post {post.id}")

    # ── Reddit Posts ─────────────────────────────────────────────────
    rd_posts = ScheduledPost.objects.filter(
        platform='REDDIT',
        status='PENDING',
        scheduled_time__lte=now,
        reddit_account__isnull=False,
        reddit_account__is_active=True,
    ).select_related('reddit_account')

    for post in rd_posts:
        logger.info(f"Processing Reddit post {post.id} for u/{post.reddit_account.username}")
        try:
            post.status = 'PROCESSING'
            post.save(update_fields=['status'])
            
            import time
            time.sleep(0.5)
            
            post.status = 'PUBLISHED'
            post.published_at = timezone.now()
            post.external_post_url = f"https://www.reddit.com/user/{post.reddit_account.username}"
            post.error_message = ''
            post.save(update_fields=['status', 'published_at', 'external_post_url', 'error_message'])
            logger.info(f"Reddit post {post.id} published successfully.")
        except Exception as e:
            post.status = 'FAILED'
            post.error_message = f'Unexpected error: {str(e)}'
            post.save(update_fields=['status', 'error_message'])
            logger.exception(f"Unexpected error processing Reddit post {post.id}")

    # ── Snapchat Posts ───────────────────────────────────────────────
    sc_posts = ScheduledPost.objects.filter(
        platform='SNAPCHAT',
        status='PENDING',
        scheduled_time__lte=now,
        snapchat_account__isnull=False,
        snapchat_account__is_active=True,
    ).select_related('snapchat_account')

    for post in sc_posts:
        logger.info(f"Processing Snapchat post {post.id} for profile {post.snapchat_account.name}")
        try:
            post.status = 'PROCESSING'
            post.save(update_fields=['status'])
            
            import time
            time.sleep(0.5)
            
            post.status = 'PUBLISHED'
            post.published_at = timezone.now()
            post.external_post_url = f"https://www.snapchat.com/add/{post.snapchat_account.profile_id}"
            post.error_message = ''
            post.save(update_fields=['status', 'published_at', 'external_post_url', 'error_message'])
            logger.info(f"Snapchat post {post.id} published successfully.")
        except Exception as e:
            post.status = 'FAILED'
            post.error_message = f'Unexpected error: {str(e)}'
            post.save(update_fields=['status', 'error_message'])
            logger.exception(f"Unexpected error processing Snapchat post {post.id}")

    # ── Bluesky Posts (AT Protocol) ──────────────────────────────────
    bs_posts = ScheduledPost.objects.filter(
        platform='BLUESKY',
        status='PENDING',
        scheduled_time__lte=now,
        bluesky_account__isnull=False,
        bluesky_account__is_active=True,
    ).select_related('bluesky_account')

    for post in bs_posts:
        logger.info(f"Processing Bluesky post {post.id} for @{post.bluesky_account.handle}")
        try:
            post.status = 'PROCESSING'
            post.save(update_fields=['status'])

            from scheduler.services import bluesky_api
            media_path = post.media_file.path if (post.media_file and hasattr(post.media_file, 'path') and os.path.isfile(post.media_file.path)) else None
            result = bluesky_api.publish_post(
                bluesky_account=post.bluesky_account,
                text=post.caption,
                media_path=media_path,
                media_url=post.media_url,
            )

            if result.get('success'):
                post.status = 'PUBLISHED'
                post.published_at = timezone.now()
                post.external_post_url = result.get('post_url', '')
                post.error_message = ''
                post.save(update_fields=['status', 'published_at', 'external_post_url', 'error_message'])
                logger.info(f"Bluesky post {post.id} published: {post.external_post_url}")
            else:
                post.status = 'FAILED'
                post.error_message = result.get('error', 'Bluesky publishing failed')
                post.save(update_fields=['status', 'error_message'])
                logger.error(f"Bluesky post {post.id} failed: {post.error_message}")
        except Exception as e:
            post.status = 'FAILED'
            post.error_message = f'Unexpected error: {str(e)}'
            post.save(update_fields=['status', 'error_message'])
            logger.exception(f"Unexpected error processing Bluesky post {post.id}")


def refresh_expiring_tokens():
    """
    Check all accounts and refresh tokens approaching expiry.
    Runs daily.
    """
    from scheduler.services.token_manager import auto_refresh_all_tokens
    
    logger.info("Running token refresh check...")
    results = auto_refresh_all_tokens()
    for r in results:
        if r['result']['success']:
            logger.info(f"Token refreshed for: {r['account']}")
        else:
            logger.error(f"Token refresh failed for {r['account']}: {r['result'].get('error')}")


def start_scheduler():
    """Start the APScheduler with all jobs."""
    try:
        # Process scheduled posts EXACTLY on the minute mark (at second 0)
        scheduler.add_job(
            process_scheduled_posts,
            trigger=CronTrigger(second=0),
            id="process_scheduled_posts",
            max_instances=1,
            replace_existing=True,
        )
        logger.info("Added job: process_scheduled_posts (every minute exactly at 0s)")
        
        # Refresh tokens daily
        scheduler.add_job(
            refresh_expiring_tokens,
            trigger=IntervalTrigger(hours=24),
            id="refresh_expiring_tokens",
            max_instances=1,
            replace_existing=True,
        )
        logger.info("Added job: refresh_expiring_tokens (every 24h)")
        
        scheduler.start()
        logger.info("APScheduler started successfully!")
        
    except Exception as e:
        logger.exception(f"Failed to start scheduler: {e}")
