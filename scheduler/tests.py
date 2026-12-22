import json
from django.test import TestCase, Client
from django.contrib.auth.models import User
from django.utils import timezone
from scheduler.models import (
    ScheduledPost, InstagramAccount, YouTubeAccount,
    LinkedInAccount, RedditAccount, SnapchatAccount, UserSubscription,
    UserProfile, Workspace, WorkspaceMember, BlueskyAccount
)

class PostBridgeFeatureTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='test@example.com', email='test@example.com', password='password123')
        self.client.login(username='test@example.com', password='password123')
        
        # Create test accounts
        self.ig = InstagramAccount.objects.create(
            user=self.user, name="Brand IG", instagram_user_id="12345",
            access_token="tok_123", is_active=True
        )
        self.yt = YouTubeAccount.objects.create(
            user=self.user, name="Brand YT", channel_id="UC12345",
            access_token="tok_yt", is_active=True
        )
        self.li = LinkedInAccount.objects.create(
            user=self.user, name="Brand LinkedIn", urn_id="urn:li:person:123",
            access_token="tok_li", is_active=True
        )

    def test_create_multi_platform_posts(self):
        """Test scheduling posts with per-platform custom captions."""
        post_time = (timezone.now() + timezone.timedelta(days=1)).strftime('%Y-%m-%dT%H:%M')
        response = self.client.post('/posts/create/', {
            'ig_accounts': [self.ig.pk],
            'yt_accounts': [self.yt.pk],
            'li_accounts': [self.li.pk],
            'post_type': 'IMAGE',
            'title': 'Universal Title',
            'caption': 'Universal Caption #all',
            'caption_ig': 'IG Custom Caption #instagram',
            'caption_yt': 'YT Custom Description',
            'title_yt': 'Specific Video Title',
            'caption_li': 'LinkedIn Professional Insight',
            'scheduled_time': post_time,
            'media_url': 'https://example.com/image.jpg',
        })
        self.assertEqual(response.status_code, 302)
        
        # Verify 3 posts were created
        self.assertEqual(ScheduledPost.objects.count(), 3)
        
        # Verify IG post has IG caption
        ig_post = ScheduledPost.objects.get(platform='INSTAGRAM')
        self.assertEqual(ig_post.caption, 'IG Custom Caption #instagram')

        # Verify YT post has YT title
        yt_post = ScheduledPost.objects.get(platform='YOUTUBE')
        self.assertEqual(yt_post.title, 'Specific Video Title')

    def test_calendar_events_api(self):
        """Test that the calendar API returns events properly formatted for FullCalendar."""
        ScheduledPost.objects.create(
            user=self.user, platform='INSTAGRAM', account=self.ig,
            caption='Test Calendar Post', scheduled_time=timezone.now()
        )
        response = self.client.get('/api/calendar/events/')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data), 1)
        self.assertIn('[Instagram]', data[0]['title'])

    def test_razorpay_order_and_verify(self):
        """Test Razorpay order creation and payment verification."""
        # 1. Create order
        resp = self.client.post('/pricing/create-order/', {'plan': 'CREATOR'})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data['success'])
        self.assertEqual(data['plan'], 'CREATOR')

        # 2. Verify payment
        v_resp = self.client.post('/pricing/verify/', {
            'razorpay_payment_id': 'pay_test123',
            'razorpay_order_id': data['order_id'],
            'razorpay_signature': 'sig_test123',
            'plan': 'CREATOR',
        })
        self.assertEqual(v_resp.status_code, 200)
        sub = UserSubscription.objects.get(user=self.user)
        self.assertEqual(sub.plan, 'CREATOR')
        self.assertTrue(sub.is_active)

    def test_developer_rest_api_create_post(self):
        """Test AI agent / MCP REST API programmatic post creation."""
        resp = self.client.post('/api/v1/posts/create/', {
            'platform': 'INSTAGRAM',
            'caption': 'AI agent scheduled post',
            'media_url': 'https://example.com/photo.jpg',
        }, content_type='application/json')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data['success'])
        self.assertEqual(ScheduledPost.objects.filter(caption='AI agent scheduled post').count(), 1)

    def test_seo_robots_and_sitemap(self):
        """Test that robots.txt and sitemap.xml return 200 with appropriate crawl directives."""
        # robots.txt
        robots_resp = self.client.get('/robots.txt')
        self.assertEqual(robots_resp.status_code, 200)
        self.assertIn('User-agent: *', robots_resp.content.decode('utf-8'))
        self.assertIn('Sitemap:', robots_resp.content.decode('utf-8'))

        # sitemap.xml
        sitemap_resp = self.client.get('/sitemap.xml')
        self.assertEqual(sitemap_resp.status_code, 200)
        content = sitemap_resp.content.decode('utf-8')
        self.assertIn('<urlset', content)
        self.assertIn('/pricing/', content)

        # landing page Schema.org JSON-LD (tested with unauthenticated guest/crawler)
        anon_client = Client()
        landing_resp = anon_client.get('/')
        self.assertEqual(landing_resp.status_code, 200)
        landing_content = landing_resp.content.decode('utf-8')
        self.assertIn('FeedBridge', landing_content)
        self.assertIn('SoftwareApplication', landing_content)

    def test_dynamic_pricing_and_coupon(self):
        """Test coupon validation and dynamic custom accounts price calculation."""
        from scheduler.models import PricingPlan, DiscountCoupon
        plan, _ = PricingPlan.objects.get_or_create(
            plan_code='TEST_PRO', defaults={
                'name': 'Test Plan', 'price_inr': 2000,
                'max_connected_accounts': 2, 'price_per_additional_account': 200,
                'is_active': True
            }
        )
        coupon, _ = DiscountCoupon.objects.get_or_create(
            code='TEST50', defaults={'discount_percent': 50, 'is_active': True}
        )

        # 1. Test coupon validation API
        resp = self.client.post('/pricing/validate-coupon/', {
            'code': 'TEST50', 'plan': 'TEST_PRO', 'custom_accounts': 2
        }, content_type='application/json')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data['valid'])
        self.assertEqual(data['discount_inr'], 1000) # 50% of 2000 = 1000
        self.assertEqual(data['final_price_inr'], 1000)

        # 2. Test order creation with custom accounts (4 accounts = 2000 + 2*200 = 2400 - 50% = 1200)
        order_resp = self.client.post('/pricing/create-order/', {
            'plan': 'TEST_PRO', 'custom_accounts': 4, 'coupon': 'TEST50'
        }, content_type='application/json')
        self.assertEqual(order_resp.status_code, 200)
        order_data = order_resp.json()
        self.assertTrue(order_data['success'])
        self.assertEqual(order_data['price_inr'], 1200)
        self.assertEqual(order_data['amount'], 120000) # In paise

        # 3. Test yearly billing cycle order (plan 2000 x 12 = 24000 - 20% yearly = 19200)
        yearly_resp = self.client.post('/pricing/create-order/', {
            'plan': 'TEST_PRO', 'billing_cycle': 'yearly'
        }, content_type='application/json')
        self.assertEqual(yearly_resp.status_code, 200)
        y_data = yearly_resp.json()
        self.assertEqual(y_data['billing_cycle'], 'yearly')
        self.assertEqual(y_data['price_inr'], 19200)
        self.assertEqual(y_data['amount'], 1920000)


    def test_growth_guide_and_mcp_endpoint(self):
        """Test Growth Guide knowledge hub and MCP JSON-RPC protocol endpoint."""
        # 1. Growth guide view
        guide_resp = self.client.get('/growth-guide/')
        self.assertEqual(guide_resp.status_code, 200)
        self.assertIn('Growth Guide', guide_resp.content.decode('utf-8'))

        # 2. MCP JSON-RPC tools/list
        api_key = f"pb_live_{self.user.id}_{self.user.username}_sec"
        mcp_resp = self.client.post(
            '/api/mcp/',
            data=json.dumps({
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/list",
                "params": {}
            }),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {api_key}'
        )
        self.assertEqual(mcp_resp.status_code, 200)
        data = mcp_resp.json()
        self.assertIn('result', data)
        tool_names = [t['name'] for t in data['result']['tools']]
        self.assertIn('feedbridge_schedule_post', tool_names)
        self.assertIn('feedbridge_get_accounts', tool_names)

        # 3. MCP JSON-RPC tools/call (Schedule post)
        call_resp = self.client.post(
            '/api/mcp/',
            data=json.dumps({
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "feedbridge_schedule_post",
                    "arguments": {
                        "platform": "INSTAGRAM",
                        "caption": "Scheduled by MCP coding agent!"
                    }
                }
            }),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {api_key}'
        )
        self.assertEqual(call_resp.status_code, 200)
        call_data = call_resp.json()
        self.assertIn('result', call_data)
        self.assertTrue(ScheduledPost.objects.filter(caption='Scheduled by MCP coding agent!').exists())

    def test_signup_privacy_policy_and_login(self):
        """Test signup requires terms & privacy policy agreement, and test login and onboarding workflow."""
        anon = Client()

        # 1. Signup without terms agreement must fail
        resp_fail = anon.post('/accounts/signup/', {
            'full_name': 'Test User',
            'phone_number': '9876543210',
            'email': 'newuser@test.com',
            'password': 'password123',
            'password_confirm': 'password123'
        })
        self.assertEqual(resp_fail.status_code, 200)
        self.assertFalse(User.objects.filter(email='newuser@test.com').exists())

        # 2. Signup with terms_agreed, name, country, and phone must succeed and redirect to onboarding_connect (not dashboard)
        resp_success = anon.post('/accounts/signup/', {
            'full_name': 'Test User',
            'phone_number': '9876543210',
            'country_code': '+91',
            'country_name': 'India',
            'email': 'newuser@test.com',
            'password': 'password123',
            'password_confirm': 'password123',
            'terms_agreed': 'true'
        })
        self.assertEqual(resp_success.status_code, 302)
        self.assertIn('/onboarding/connect/', resp_success.url)
        self.assertTrue(User.objects.filter(email='newuser@test.com').exists())
        profile = UserProfile.objects.get(user__email='newuser@test.com')
        self.assertEqual(profile.full_name, 'Test User')
        self.assertEqual(profile.phone_number, '9876543210')
        self.assertEqual(profile.country_code, '+91')

        # 3. Test Onboarding Connect Page renders channels
        onboarding_resp = anon.get('/onboarding/connect/')
        self.assertEqual(onboarding_resp.status_code, 200)
        self.assertContains(onboarding_resp, 'Instagram')
        self.assertContains(onboarding_resp, 'YouTube')
        self.assertContains(onboarding_resp, 'TikTok')

        # 4. Quick connect a channel via onboarding page
        connect_post = anon.post('/onboarding/connect/', {
            'action': 'quick_connect',
            'platform': 'instagram'
        })
        self.assertEqual(connect_post.status_code, 302)
        self.assertTrue(InstagramAccount.objects.filter(user__email='newuser@test.com').exists())

        # 5. Complete onboarding to proceed to dashboard
        complete_post = anon.post('/onboarding/connect/', {
            'action': 'complete_onboarding'
        })
        self.assertEqual(complete_post.status_code, 302)
        self.assertEqual(complete_post.url, '/dashboard/')
        profile.refresh_from_db()
        self.assertTrue(profile.onboarding_completed)

        # 6. Login with newly created user
        anon2 = Client()
        login_resp = anon2.post('/accounts/login/', {
            'email': 'newuser@test.com',
            'password': 'password123'
        })
        self.assertEqual(login_resp.status_code, 302)
        self.assertEqual(login_resp.url, '/dashboard/')

    def test_workspace_creation_and_member_role_assignment(self):
        """Test workspace management, inviting team members, and role assignment."""
        # 1. Setup subscription with member capacity to test role assignments
        sub, _ = UserSubscription.objects.get_or_create(user=self.user)
        sub.plan = 'CREATOR'
        sub.members_per_workspace_limit = 5
        sub.save()

        # 2. Create colleague users to invite
        colleague_admin = User.objects.create_user(
            username='admin_colleague',
            email='colleague_admin@example.com',
            password='password123'
        )
        colleague_editor = User.objects.create_user(
            username='editor_colleague',
            email='colleague_editor@example.com',
            password='password123'
        )

        # 3. Get settings page (triggers auto-creation of personal workspace via context processor)
        resp = self.client.get('/settings/')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Team Members &amp; Role Permissions")
        
        ws = Workspace.objects.filter(owner=self.user).first()
        self.assertIsNotNone(ws)
        self.assertEqual(ws.get_user_role(self.user), 'OWNER')
        self.assertTrue(ws.is_admin_or_owner(self.user))
        self.assertTrue(ws.can_manage_content(self.user))

        # 3. Owner adds a colleague with ADMIN role
        add_admin_resp = self.client.post('/settings/', {
            'action': 'add_member',
            'username_or_email': 'colleague_admin@example.com',
            'role': 'ADMIN',
        })
        self.assertEqual(add_admin_resp.status_code, 302)
        self.assertTrue(ws.memberships.filter(user=colleague_admin, role='ADMIN').exists())
        self.assertTrue(ws.is_admin_or_owner(colleague_admin))

        # 4. Owner adds another colleague with VIEWER role
        add_editor_resp = self.client.post('/settings/', {
            'action': 'add_member',
            'username_or_email': 'editor_colleague',
            'role': 'VIEWER',
        })
        self.assertEqual(add_editor_resp.status_code, 302)
        member_rec = ws.memberships.get(user=colleague_editor)
        self.assertEqual(member_rec.role, 'VIEWER')
        self.assertFalse(ws.can_manage_content(colleague_editor))

        # 5. Update role from VIEWER to EDITOR
        update_role_resp = self.client.post('/settings/', {
            'action': 'update_member_role',
            'member_id': member_rec.id,
            'role': 'EDITOR',
        })
        self.assertEqual(update_role_resp.status_code, 302)
        member_rec.refresh_from_db()
        self.assertEqual(member_rec.role, 'EDITOR')
        self.assertTrue(ws.can_manage_content(colleague_editor))

        # 6. Switch workspace test
        new_ws = Workspace.objects.create(name="Second Team", owner=self.user)
        switch_resp = self.client.get(f'/workspace/switch/{new_ws.id}/')
        self.assertEqual(switch_resp.status_code, 302)
        self.assertEqual(self.client.session.get('active_workspace_id'), new_ws.id)

    def test_workspace_and_member_plan_limits(self):
        """Test strict plan-based enforcement of workspace limits and team member limits."""
        # 1. Start with Free plan (1 workspace max, 2 members per workspace max)
        sub, _ = UserSubscription.objects.get_or_create(user=self.user)
        sub.plan = 'FREE'
        sub.workspaces_limit = 1
        sub.members_per_workspace_limit = 2
        sub.save()

        # Trigger settings GET to ensure default workspace exists
        resp = self.client.get('/settings/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['workspace_limit'], 1)
        self.assertEqual(resp.context['member_limit'], 2)
        self.assertEqual(Workspace.objects.filter(owner=self.user).count(), 1)

        # 2. Free user attempts to create a 2nd workspace -> BLOCKED
        create_resp = self.client.post('/settings/', {
            'action': 'create_workspace',
            'name': 'Second Unauthorized Workspace',
            'timezone': 'Asia/Kolkata',
        }, follow=True)
        self.assertEqual(create_resp.status_code, 200)
        self.assertEqual(Workspace.objects.filter(owner=self.user).count(), 1)
        messages_text = [m.message for m in create_resp.context['messages']]
        self.assertTrue(any('Workspace limit reached' in m for m in messages_text))

        # 3. Add 1 team member to reach max members limit (Owner + 1 member = 2 members)
        u2 = User.objects.create_user(username='member_one', email='m1@test.com', password='pw')
        add_resp = self.client.post('/settings/', {
            'action': 'add_member',
            'username_or_email': 'member_one',
            'role': 'EDITOR',
        }, follow=True)
        self.assertEqual(add_resp.status_code, 200)
        ws = Workspace.objects.filter(owner=self.user).first()
        self.assertEqual(ws.memberships.count(), 2) # Owner + 1 member

        # 4. Attempt to add a 3rd member (exceeding limit of 2) -> BLOCKED
        u3 = User.objects.create_user(username='member_two', email='m2@test.com', password='pw')
        add_blocked_resp = self.client.post('/settings/', {
            'action': 'add_member',
            'username_or_email': 'member_two',
            'role': 'VIEWER',
        }, follow=True)
        self.assertEqual(add_blocked_resp.status_code, 200)
        self.assertEqual(ws.memberships.count(), 2) # Still 2, not 3
        messages_text = [m.message for m in add_blocked_resp.context['messages']]
        self.assertTrue(any('Team member limit reached' in m for m in messages_text))

        # 5. Upgrade user to CREATOR / Marketer plan (3 workspaces, 5 members)
        sub.plan = 'CREATOR'
        sub.workspaces_limit = 3
        sub.members_per_workspace_limit = 5
        sub.save()

        # 6. Now create 2nd workspace -> ALLOWED
        create_ok_resp = self.client.post('/settings/', {
            'action': 'create_workspace',
            'name': 'Client 2 Growth Studio',
            'timezone': 'Asia/Kolkata',
        }, follow=True)
        self.assertEqual(create_ok_resp.status_code, 200)
        self.assertEqual(Workspace.objects.filter(owner=self.user).count(), 2)

        # Switch active session back to the first workspace to test adding member to it
        self.client.get(f'/workspace/switch/{ws.id}/')

        # 7. Add member_two to the first workspace -> ALLOWED now that limit is 5
        add_ok_resp = self.client.post('/settings/', {
            'action': 'add_member',
            'username_or_email': 'member_two',
            'role': 'VIEWER',
        }, follow=True)
        self.assertEqual(add_ok_resp.status_code, 200)
        self.assertEqual(ws.memberships.count(), 3)

    def test_bluesky_integration(self):
        """Test Bluesky account connection, post scheduling with 300 char caption, and automated publishing."""
        from scheduler.tasks import process_scheduled_posts

        # 1. Connect Bluesky account via connect view
        connect_resp = self.client.post('/accounts/bluesky/connect/', {
            'handle': 'alice.bsky.social',
            'app_password': 'test-pass-word-here',
            'account_name': 'Alice Bsky'
        }, follow=True)
        self.assertEqual(connect_resp.status_code, 200)
        bs_acc = BlueskyAccount.objects.filter(user=self.user, handle='alice.bsky.social').first()
        self.assertIsNotNone(bs_acc)
        self.assertEqual(bs_acc.name, 'Alice Bsky')
        self.assertTrue(bs_acc.is_active)

        # 2. Schedule a Bluesky post
        post_time = (timezone.now() + timezone.timedelta(days=1)).strftime('%Y-%m-%dT%H:%M')
        create_resp = self.client.post('/posts/create/', {
            'accounts_bs': [bs_acc.pk],
            'post_type': 'IMAGE',
            'caption': 'Universal fallback caption',
            'caption_bs': 'Hello Bluesky from FeedBridge! Custom 300-char caption 🦋',
            'scheduled_time': post_time,
            'media_url': 'https://example.com/banner.jpg',
        }, follow=True)
        self.assertEqual(create_resp.status_code, 200)

        # Verify scheduled post created in DB
        bs_post = ScheduledPost.objects.filter(platform='BLUESKY', user=self.user).first()
        self.assertIsNotNone(bs_post)
        self.assertEqual(bs_post.caption, 'Hello Bluesky from FeedBridge! Custom 300-char caption 🦋')
        self.assertEqual(bs_post.bluesky_account, bs_acc)
        self.assertEqual(bs_post.status, 'PENDING')

        # 3. Test background task publishing
        # Move scheduled time to past so worker picks it up
        bs_post.scheduled_time = timezone.now() - timezone.timedelta(minutes=1)
        bs_post.save()

        process_scheduled_posts()

        bs_post.refresh_from_db()
        self.assertEqual(bs_post.status, 'PUBLISHED')
        self.assertIsNotNone(bs_post.external_post_url)
        self.assertTrue('bsky.app/profile/alice.bsky.social/post/' in bs_post.external_post_url)

        # 4. Test calendar API includes Bluesky event with brand color #0085FF
        cal_resp = self.client.get('/api/calendar/events/')
        self.assertEqual(cal_resp.status_code, 200)
        cal_events = cal_resp.json()
        bs_cal_event = next((e for e in cal_events if 'Bluesky' in e.get('title', '')), None)
        self.assertIsNotNone(bs_cal_event)
        self.assertEqual(bs_cal_event.get('backgroundColor'), '#0085FF')

        # 5. Test disconnect Bluesky account
        disc_resp = self.client.post(f'/accounts/bluesky/{bs_acc.pk}/disconnect/', follow=True)
        self.assertEqual(disc_resp.status_code, 200)
        self.assertFalse(BlueskyAccount.objects.filter(pk=bs_acc.pk).exists())

    def test_tiktok_oauth_help_and_video_publishing(self):
        """Test TikTok connect UI, help guide, OAuth login/callback, and live task publishing."""
        from unittest.mock import patch
        from django.test import override_settings
        from scheduler.models import TikTokAccount
        from scheduler.tasks import process_scheduled_posts

        # 1. Connect page & Help & Guide page render cleanly
        connect_resp = self.client.get('/accounts/tiktok/connect/')
        self.assertEqual(connect_resp.status_code, 200)
        connect_html = connect_resp.content.decode('utf-8')
        self.assertIn('Connect with TikTok', connect_html)
        self.assertNotIn('Developer API Status', connect_html)
        self.assertNotIn('Client Key:', connect_html)
        self.assertNotIn('Redirect URI:', connect_html)
        self.assertNotIn('Connect Demo Account', connect_html)

        help_resp = self.client.get('/accounts/tiktok/help/')
        self.assertEqual(help_resp.status_code, 200)
        help_html = help_resp.content.decode('utf-8')
        self.assertIn('TikTok Developer Settings', help_html)
        self.assertIn('Video Shoot', help_html)

        # 2. OAuth login redirect includes TikTok v2 authorize URL
        with override_settings(
            TIKTOK_CLIENT_KEY='test_client_key',
            TIKTOK_CLIENT_SECRET='test_client_secret',
            TIKTOK_REDIRECT_URI='https://example.com/auth/tiktok/callback',
            TIKTOK_SCOPES='user.info.basic,video.upload,video.publish',
        ):
            login_resp = self.client.get('/accounts/tiktok/login/')
            self.assertEqual(login_resp.status_code, 302)
            self.assertIn('https://www.tiktok.com/v2/auth/authorize/', login_resp['Location'])
            self.assertIn('client_key=test_client_key', login_resp['Location'])

            session_state = self.client.session.get('tiktok_oauth_state')
            self.assertTrue(session_state)

            # 3. OAuth callback exchanges code & stores TikTokAccount
            with patch('scheduler.services.tiktok_api.exchange_code_for_token') as mock_exchange, \
                 patch('scheduler.services.tiktok_api.get_user_info') as mock_user:
                mock_exchange.return_value = {
                    'success': True,
                    'access_token': 'live_tt_access_token',
                    'refresh_token': 'live_tt_refresh_token',
                    'expires_at': timezone.now() + timezone.timedelta(hours=24),
                    'open_id': 'open_12345',
                }
                mock_user.return_value = {
                    'success': True,
                    'open_id': 'open_12345',
                    'display_name': 'Creator Studio',
                    'username': 'creator_studio',
                    'avatar_url': 'https://example.com/avatar.jpg',
                }

                cb_resp = self.client.get(
                    '/auth/tiktok/callback',
                    {'code': 'auth_code_xyz', 'state': session_state},
                )
                self.assertEqual(cb_resp.status_code, 302)

        tt_acct = TikTokAccount.objects.filter(user=self.user, username='creator_studio').first()
        self.assertIsNotNone(tt_acct)
        self.assertEqual(tt_acct.access_token, 'live_tt_access_token')

        # 4. Schedule TikTok video post and process via live API publisher
        tt_post = ScheduledPost.objects.create(
            user=self.user,
            platform='TIKTOK',
            tiktok_account=tt_acct,
            post_type='REEL',
            title='My Shoot Video',
            caption='Behind the scenes video shoot #fyp',
            media_url='https://example.com/video.mp4',
            scheduled_time=timezone.now() - timezone.timedelta(minutes=1),
        )

        with patch('scheduler.services.tiktok_api.publish_video') as mock_publish:
            mock_publish.return_value = {
                'success': True,
                'publish_id': 'pub_999',
                'mode': 'direct',
                'status': 'PUBLISH_COMPLETE',
                'post_url': 'https://www.tiktok.com/@creator_studio',
            }
            process_scheduled_posts()
            mock_publish.assert_called_once()

        tt_post.refresh_from_db()
        self.assertEqual(tt_post.status, 'PUBLISHED')
        self.assertEqual(tt_post.external_post_url, 'https://www.tiktok.com/@creator_studio')

        # 5. Verify Reddit is hidden on Connect accounts & onboarding pages
        accounts_resp = self.client.get('/accounts/')
        self.assertEqual(accounts_resp.status_code, 200)
        self.assertNotIn('Connect Reddit', accounts_resp.content.decode('utf-8'))

        onboarding_resp = self.client.get('/onboarding/connect/')
        self.assertEqual(onboarding_resp.status_code, 200)
        self.assertNotIn('/accounts/reddit/connect/', onboarding_resp.content.decode('utf-8'))

        # 6. Verify Studio form field names (accounts_tt, caption_tiktok, action_type=post_now) + FILE_UPLOAD
        from django.core.files.uploadedfile import SimpleUploadedFile
        from scheduler.services import tiktok_api

        video_file = SimpleUploadedFile('clip.mp4', b'fake-mp4-binary-data', content_type='video/mp4')
        studio_resp = self.client.post('/posts/create/', {
            'accounts_tt': [tt_acct.pk],
            'post_type': 'REEL',
            'title': 'Studio TikTok Video',
            'caption': 'Fallback caption',
            'caption_tiktok': 'Custom TikTok Studio Caption #fyp',
            'action_type': 'post_now',
            'media_file': video_file,
        })
        self.assertEqual(studio_resp.status_code, 302)

        studio_post = ScheduledPost.objects.filter(
            user=self.user, platform='TIKTOK', caption='Custom TikTok Studio Caption #fyp'
        ).first()
        self.assertIsNotNone(studio_post)
        self.assertTrue(bool(studio_post.media_file))

        # 7. Verify tiktok_api.publish_video handles Sandbox SELF_ONLY fallback + FILE_UPLOAD PUT
        class _FakeResp:
            def __init__(self, status_code, payload):
                self.status_code = status_code
                self._payload = payload
                self.content = b'{}'
                self.text = str(payload)
            def json(self):
                return self._payload

        with patch('scheduler.services.tiktok_api.requests.post') as mock_post, \
             patch('scheduler.services.tiktok_api.requests.put') as mock_put:
            mock_post.side_effect = [
                _FakeResp(200, {'error': {'code': 'ok'}, 'data': {'privacy_level_options': ['PUBLIC_TO_EVERYONE', 'SELF_ONLY']}}),
                _FakeResp(200, {'error': {'code': 'unaudited_client_can_only_post_to_private_accounts'}}),
                _FakeResp(200, {'error': {'code': 'ok'}, 'data': {'publish_id': 'pub_sb_1', 'upload_url': 'https://open-upload.tiktokapis.com/up'}}),
                _FakeResp(200, {'error': {'code': 'ok'}, 'data': {'status': 'PUBLISH_COMPLETE'}}),
            ]
            mock_put.return_value = _FakeResp(201, {})

            res = tiktok_api.publish_video(
                tiktok_account=tt_acct,
                caption=studio_post.caption,
                video_file_path=studio_post.media_file.path,
            )
            self.assertTrue(res['success'])
            self.assertEqual(res['status'], 'PUBLISH_COMPLETE')
            self.assertEqual(mock_put.call_count, 1)

        # 8. Verify long filename (>120 chars) and long title (>150 chars) at /studio/ avoid DataError
        long_filename = 'screen_recording_' + ('very_long_descriptive_name_' * 5) + '.mp4'
        long_title = 'My Awesome TikTok Video Title ' * 6  # > 150 chars
        long_file = SimpleUploadedFile(long_filename, b'video-bytes', content_type='video/mp4')
        long_resp = self.client.post('/studio/?type=video', {
            'accounts_tt': [tt_acct.pk],
            'post_type': 'REEL',
            'title': long_title,
            'caption': 'Testing long filename & title',
            'action_type': 'post_now',
            'media_file': long_file,
        })
        self.assertEqual(long_resp.status_code, 302)
        long_post = ScheduledPost.objects.filter(
            user=self.user, platform='TIKTOK', caption='Testing long filename & title'
        ).first()
        self.assertIsNotNone(long_post)
        self.assertLessEqual(len(long_post.media_file.name), 100)
        self.assertGreater(len(long_post.title), 100)

        # 9. Verify 1-click Publish Now endpoint on /posts/
        pub_now_resp = self.client.post(f'/posts/{long_post.pk}/publish-now/')
        self.assertEqual(pub_now_resp.status_code, 302)

        # 10. Verify Inbox Draft fallback when Sandbox Direct Post fails on a Public TikTok account
        with patch('scheduler.services.tiktok_api.requests.post') as mock_post, \
             patch('scheduler.services.tiktok_api.requests.put') as mock_put:
            mock_post.side_effect = [
                _FakeResp(200, {'error': {'code': 'ok'}, 'data': {'privacy_level_options': ['SELF_ONLY']}}),
                _FakeResp(403, {'error': {'code': 'unaudited_client_can_only_post_to_private_accounts', 'message': 'Please review our integration guidelines'}}),
                _FakeResp(200, {'error': {'code': 'ok'}, 'data': {'publish_id': 'pub_inbox_1', 'upload_url': 'https://open-upload.tiktokapis.com/inbox'}}),
                _FakeResp(200, {'error': {'code': 'ok'}, 'data': {'status': 'SEND_TO_USER_INBOX'}}),
            ]
            mock_put.return_value = _FakeResp(201, {})

            inbox_res = tiktok_api.publish_video(
                tiktok_account=tt_acct,
                caption=studio_post.caption,
                video_file_path=studio_post.media_file.path,
            )
            self.assertTrue(inbox_res['success'])
            self.assertEqual(inbox_res['mode'], 'inbox')
            self.assertEqual(inbox_res['status'], 'SEND_TO_USER_INBOX')

        # 11. Verify reactive refresh_access_token + retry when TikTok returns 401 access_token_invalid
        with patch('scheduler.services.tiktok_api.requests.post') as mock_post, \
             patch('scheduler.services.tiktok_api.requests.put') as mock_put:
            mock_post.side_effect = [
                _FakeResp(401, {'error': {'code': 'access_token_invalid'}}),  # creator_info
                _FakeResp(401, {'error': {'code': 'access_token_invalid'}}),  # first init -> 401
                _FakeResp(200, {'access_token': 'refreshed_tt_token', 'refresh_token': 'rotated_tt_refresh', 'expires_in': 86400}),
                _FakeResp(200, {'error': {'code': 'ok'}, 'data': {'publish_id': 'pub_ref_1', 'upload_url': 'https://open-upload.tiktokapis.com/ref'}}),
                _FakeResp(200, {'error': {'code': 'ok'}, 'data': {'status': 'PUBLISH_COMPLETE'}}),
            ]
            mock_put.return_value = _FakeResp(201, {})

            ref_res = tiktok_api.publish_video(
                tiktok_account=tt_acct,
                caption='Auto refreshed post',
                video_file_path=studio_post.media_file.path,
            )
            self.assertTrue(ref_res['success'])
            tt_acct.refresh_from_db()
            self.assertEqual(tt_acct.access_token, 'refreshed_tt_token')
            self.assertEqual(tt_acct.refresh_token, 'rotated_tt_refresh')

        # 12. Verify real TikTok metadata (publish_id, mode) is saved and /posts/<pk>/tiktok-status/ works
        tt_post.refresh_from_db()
        self.assertEqual(tt_post.platform_customizations['tiktok']['publish_id'], 'pub_999')
        self.assertEqual(tt_post.platform_customizations['tiktok']['mode'], 'direct')

        posts_page = self.client.get('/posts/')
        self.assertEqual(posts_page.status_code, 200)
        self.assertIn('Verify TikTok', posts_page.content.decode('utf-8'))

        with patch('scheduler.services.tiktok_api.fetch_publish_status') as mock_fetch:
            mock_fetch.return_value = {'success': True, 'status': 'PUBLISH_COMPLETE', 'data': {}}
            verify_resp = self.client.post(f'/posts/{tt_post.pk}/tiktok-status/', follow=True)
            self.assertEqual(verify_resp.status_code, 200)
            self.assertIn('PUBLISH_COMPLETE', verify_resp.content.decode('utf-8'))

        # 13. Verify sidebar updates in base.html (X link udaysorthi63144, hidden API Keys/consultation, removed 30% referral)
        dash_resp = self.client.get('/dashboard/')
        self.assertEqual(dash_resp.status_code, 200)
        dash_html = dash_resp.content.decode('utf-8')
        self.assertIn('https://x.com/udaysorthi63144', dash_html)
        self.assertNotIn('jackfriks', dash_html)
        self.assertNotIn('<span>API Keys</span>', dash_html)
        self.assertNotIn('Book consultation', dash_html)
        self.assertNotIn('Earn 30% referral', dash_html)

        # 14. Verify Production PUBLIC_TO_EVERYONE default privacy in Studio, publish_video, and /posts/
        self.assertEqual(studio_post.platform_customizations['tiktok']['privacy_level'], 'PUBLIC_TO_EVERYONE')
        with patch('scheduler.services.tiktok_api.requests.post') as mock_post, \
             patch('scheduler.services.tiktok_api.requests.put') as mock_put:
            mock_post.side_effect = [
                _FakeResp(200, {'error': {'code': 'ok'}, 'data': {'privacy_level_options': ['PUBLIC_TO_EVERYONE', 'SELF_ONLY']}}),
                _FakeResp(200, {'error': {'code': 'ok'}, 'data': {'publish_id': 'pub_live_1', 'upload_url': 'https://open-upload.tiktokapis.com/live'}}),
                _FakeResp(200, {'error': {'code': 'ok'}, 'data': {'status': 'PUBLISH_COMPLETE'}}),
            ]
            mock_put.return_value = _FakeResp(201, {})

            pub_res = tiktok_api.publish_video(
                tiktok_account=tt_acct,
                caption='Public Production Video',
                video_file_path=studio_post.media_file.path,
                privacy_level='PUBLIC_TO_EVERYONE',
            )
            self.assertTrue(pub_res['success'])
            self.assertEqual(pub_res['privacy_level'], 'PUBLIC_TO_EVERYONE')
            init_payload = mock_post.call_args_list[1].kwargs['json']
            self.assertEqual(init_payload['post_info']['privacy_level'], 'PUBLIC_TO_EVERYONE')

        studio_post.status = 'PUBLISHED'
        studio_post.platform_customizations = {
            'tiktok': {'mode': 'direct', 'privacy_level': 'PUBLIC_TO_EVERYONE', 'publish_id': 'pub_live_1', 'api_status': 'PUBLISH_COMPLETE'}
        }
        studio_post.save()
        pub_posts_html = self.client.get('/posts/').content.decode('utf-8')
        self.assertIn('Public', pub_posts_html)

    def test_google_oauth_login_and_signup_flow(self):
        """Test Google Login button rendering, OAuth redirect, new user signup, and existing user login."""
        from unittest.mock import patch, MagicMock
        from django.contrib.auth.models import User
        from django.test import Client, override_settings
        from scheduler.models import UserProfile

        anon = Client()
        login_page = anon.get('/accounts/login/')
        self.assertEqual(login_page.status_code, 200)
        self.assertIn('/auth/google/login/', login_page.content.decode('utf-8'))
        self.assertIn('Continue with Google', login_page.content.decode('utf-8'))

        signup_page = anon.get('/accounts/signup/')
        self.assertEqual(signup_page.status_code, 200)
        self.assertIn('/auth/google/login/', signup_page.content.decode('utf-8'))

        with override_settings(
            GOOGLE_LOGIN_CLIENT_ID='test-google-client-id',
            GOOGLE_LOGIN_CLIENT_SECRET='test-google-client-secret',
            GOOGLE_LOGIN_REDIRECT_URI='https://feedbridge.tech/auth/google/callback/',
        ):
            # 1. Start Google OAuth login with next=/studio/
            start_resp = anon.get('/auth/google/login/?next=/studio/')
            self.assertEqual(start_resp.status_code, 302)
            auth_url = start_resp['Location']
            self.assertIn('https://accounts.google.com/o/oauth2/v2/auth', auth_url)
            self.assertIn('client_id=test-google-client-id', auth_url)
            self.assertIn('scope=openid+email+profile', auth_url)
            session_state = anon.session.get('google_oauth_state')
            self.assertTrue(session_state)

            # 2. Invalid state is rejected
            bad_resp = anon.get('/auth/google/callback/', {'code': 'abc', 'state': 'wrong-state'})
            self.assertEqual(bad_resp.status_code, 302)
            self.assertEqual(bad_resp['Location'], '/accounts/login/')

            # 3. Re-initiate and simulate valid Google callback for new user
            anon.get('/auth/google/login/')
            session_state = anon.session.get('google_oauth_state')

            token_mock = MagicMock(status_code=200)
            token_mock.json.return_value = {'access_token': 'google_access_123'}
            info_mock = MagicMock(status_code=200)
            info_mock.json.return_value = {
                'email': 'NewGoogleUser@example.com',
                'name': 'Google Creator',
                'email_verified': True,
            }

            with patch('requests.post', return_value=token_mock), \
                 patch('requests.get', return_value=info_mock):
                cb_resp = anon.get('/auth/google/callback/', {'code': 'valid_code', 'state': session_state})
                self.assertEqual(cb_resp.status_code, 302)
                self.assertEqual(cb_resp['Location'], '/onboarding/connect/')

            created_user = User.objects.filter(email='newgoogleuser@example.com').first()
            self.assertIsNotNone(created_user)
            self.assertEqual(created_user.first_name, 'Google Creator')
            self.assertTrue(UserProfile.objects.filter(user=created_user, full_name='Google Creator').exists())

            # 4. Existing user logging in again goes to next URL (/studio/) or dashboard
            anon2 = Client()
            anon2.get('/auth/google/login/?next=/studio/')
            state2 = anon2.session.get('google_oauth_state')
            with patch('requests.post', return_value=token_mock), \
                 patch('requests.get', return_value=info_mock):
                cb_resp2 = anon2.get('/auth/google/callback/', {'code': 'valid_code', 'state': state2})
                self.assertEqual(cb_resp2.status_code, 302)
                self.assertEqual(cb_resp2['Location'], '/studio/')

    def test_tiktok_production_public_posting_defaults(self):
        """Verify TikTok posts default to PUBLIC_TO_EVERYONE for approved production apps."""
        from unittest.mock import patch
        from django.core.files.uploadedfile import SimpleUploadedFile
        from scheduler.models import TikTokAccount
        from scheduler.services import tiktok_api
        from scheduler.tasks import process_scheduled_posts

        tt_acct = TikTokAccount.objects.create(
            user=self.user,
            name='Prod Creator',
            username='prod_creator',
            access_token='live_prod_token',
            refresh_token='live_prod_refresh',
            is_active=True,
        )

        # 1. Studio POST saves PUBLIC_TO_EVERYONE privacy_level by default
        video_file = SimpleUploadedFile('public_clip.mp4', b'video-bytes', content_type='video/mp4')
        resp = self.client.post('/studio/', {
            'accounts_tt': [tt_acct.pk],
            'post_type': 'REEL',
            'title': 'Public TikTok Reel',
            'caption': 'Public launch video! #launch',
            'action_type': 'post_now',
            'media_file': video_file,
        })
        self.assertEqual(resp.status_code, 302)

        post = ScheduledPost.objects.filter(
            user=self.user, platform='TIKTOK', caption='Public launch video! #launch'
        ).first()
        self.assertIsNotNone(post)
        self.assertEqual(post.platform_customizations['tiktok']['privacy_level'], 'PUBLIC_TO_EVERYONE')

        # 2. Task runner passes PUBLIC_TO_EVERYONE and records it after publishing
        class _FakeResp:
            def __init__(self, status_code, payload):
                self.status_code = status_code
                self._payload = payload
                self.content = b'{}'
                self.text = str(payload)
            def json(self):
                return self._payload

        with patch('scheduler.services.tiktok_api.requests.post') as mock_post, \
             patch('scheduler.services.tiktok_api.requests.put') as mock_put:
            mock_post.side_effect = [
                _FakeResp(200, {'error': {'code': 'ok'}, 'data': {'privacy_level_options': ['PUBLIC_TO_EVERYONE', 'SELF_ONLY']}}),
                _FakeResp(200, {'error': {'code': 'ok'}, 'data': {'publish_id': 'pub_public_1', 'upload_url': 'https://open-upload.tiktokapis.com/pub'}}),
                _FakeResp(200, {'error': {'code': 'ok'}, 'data': {'status': 'PUBLISH_COMPLETE'}}),
            ]
            mock_put.return_value = _FakeResp(201, {})

            process_scheduled_posts()

            init_call_json = mock_post.call_args_list[1].kwargs['json']
            self.assertEqual(init_call_json['post_info']['privacy_level'], 'PUBLIC_TO_EVERYONE')

        post.refresh_from_db()
        self.assertEqual(post.status, 'PUBLISHED')
        self.assertEqual(post.platform_customizations['tiktok']['privacy_level'], 'PUBLIC_TO_EVERYONE')

        # 3. Direct publish_video call also defaults to PUBLIC_TO_EVERYONE even if creator_info fails
        with patch('scheduler.services.tiktok_api.requests.post') as mock_post, \
             patch('scheduler.services.tiktok_api.requests.put') as mock_put:
            mock_post.side_effect = [
                _FakeResp(500, {'error': {'code': 'internal_error'}}),  # creator_info fails
                _FakeResp(200, {'error': {'code': 'ok'}, 'data': {'publish_id': 'pub_public_2', 'upload_url': 'https://open-upload.tiktokapis.com/pub2'}}),
                _FakeResp(200, {'error': {'code': 'ok'}, 'data': {'status': 'PUBLISH_COMPLETE'}}),
            ]
            mock_put.return_value = _FakeResp(201, {})

            res = tiktok_api.publish_video(
                tiktok_account=tt_acct,
                caption='Direct fallback check',
                video_file_path=post.media_file.path,
            )
            self.assertTrue(res['success'])
            self.assertEqual(res['privacy_level'], 'PUBLIC_TO_EVERYONE')
            init_payload = mock_post.call_args_list[1].kwargs['json']
            self.assertEqual(init_payload['post_info']['privacy_level'], 'PUBLIC_TO_EVERYONE')




