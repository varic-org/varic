from unittest import mock

from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings

from ..factories import (
    mkproject,
    workspace_for,
)
from ..models import (
    EmailVerification,
    Project,
    Workspace,
    WorkspaceDomain,
    WorkspaceMembership,
)


@override_settings(RESEND_API_KEY='')
class SignupFlowTest(TestCase):
    """Sign-up is the front door for the internet. These pin the things that would
    be quietly catastrophic rather than merely broken.

    Mail is force-disabled here as well as in settings. Belt and braces on purpose:
    these tests sign up fixture addresses, and a live provider accepts them and then
    hard-bounces — the suite would quietly degrade the sending reputation of a real
    domain every time anyone ran it.
    """

    def _csrf(self):
        self.client.get('/api/devtools/csrf/')

    def _signup(self, email='new@acme.com', password='a-properly-long-one'):
        self._csrf()
        return self.client.post(
            '/api/devtools/signup/',
            data={'email': email, 'password': password},
            content_type='application/json',
        )

    def test_signup_creates_an_account_and_signs_it_in(self):
        """The session matters: without it the very next call — verifying the address
        we just mailed about — 401s, and the mandatory-session gate bounces a user who
        has been an account holder for one millisecond straight back to /login."""
        r = self._signup()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.client.get('/api/devtools/me/').status_code, 200)

    def test_signup_mints_a_personal_workspace_and_makes_it_active(self):
        """The create-or-join fork is gone: a new account owns a workspace from its
        first request. OWNER/ACTIVE because it is theirs, and `active_workspace_id`
        is written AFTER auth_login — login() flushes the session when it already
        holds a different authenticated user, so a write before the call is silently
        dropped on that branch and the account lands nowhere."""
        r = self._signup(email='solo@acme.com')
        self.assertEqual(r.status_code, 200, r.content)
        user = User.objects.get(email='solo@acme.com')
        m = WorkspaceMembership.objects.get(user=user)
        self.assertEqual(m.role, WorkspaceMembership.Role.OWNER)
        self.assertEqual(m.status, WorkspaceMembership.Status.ACTIVE)
        self.assertEqual(m.workspace.slug, f'ws-{user.id}')
        self.assertEqual(m.workspace.name, "solo's workspace")
        self.assertEqual(self.client.session['active_workspace_id'], m.workspace_id)
        listed = self.client.get('/api/devtools/workspaces/').json()
        self.assertEqual([w['slug'] for w in listed], [f'ws-{user.id}'])
        self.assertTrue(listed[0]['is_active'], listed[0])

    def test_the_active_workspace_survives_signing_up_over_another_session(self):
        """The flush branch, pinned. django.contrib.auth.login() FLUSHes the session when
        it already holds a different authenticated user — the browser someone else was
        signed into. A write placed before that call is silently discarded there and
        nowhere else, which is the shape of bug that only ever reproduces on a colleague's
        laptop."""
        squatter = User.objects.create_user('sitting@acme.com', 'sitting@acme.com', 'pw')
        self.client.force_login(squatter)
        r = self._signup(email='over@acme.com')
        self.assertEqual(r.status_code, 200, r.content)
        user = User.objects.get(email='over@acme.com')
        m = WorkspaceMembership.objects.get(user=user)
        self.assertEqual(self.client.session['active_workspace_id'], m.workspace_id)

    def test_the_personal_workspace_claims_no_domain(self):
        """A workspace the user never asked for must never squat the company domain:
        a claim would put the next colleague to sign up into a stranger's workspace."""
        self._signup(email='first@corp.example')
        self.assertEqual(WorkspaceDomain.objects.count(), 0)

    def test_a_second_signup_on_the_same_domain_gets_its_own(self):
        self._signup(email='a@corp.example')
        self.client.logout()
        self._signup(email='b@corp.example')
        self.assertEqual(Workspace.objects.count(), 2)
        self.assertEqual(WorkspaceMembership.objects.count(), 2)

    def test_a_weak_password_is_refused_with_the_real_reason(self):
        r = self._signup(email='weak@acme.com', password='1234')
        self.assertEqual(r.status_code, 400)
        self.assertIn('at least 10 characters', r.json()['detail'])

    def test_a_duplicate_email_is_refused_case_insensitively(self):
        self._signup(email='dupe@acme.com')
        self.client.logout()
        r = self._signup(email='DUPE@acme.com')
        self.assertEqual(r.status_code, 400)
        self.assertIn('already registered', r.json()['detail'])

    def test_verification_accepts_the_code_and_the_token(self):
        self._signup(email='verify@acme.com')
        ev = EmailVerification.objects.get(user__email='verify@acme.com')
        self._csrf()
        r = self.client.post(
            '/api/devtools/verify-email/', data={'code': ev.code}, content_type='application/json'
        )
        self.assertEqual(r.status_code, 200, r.content)
        ev.refresh_from_db()
        self.assertTrue(ev.is_verified)

    def test_a_wrong_code_is_refused_and_counted(self):
        """A 6-digit code is 10^6 — trivially exhaustible without a cap."""
        self._signup(email='brute@acme.com')
        self._csrf()
        for _ in range(3):
            self.client.post(
                '/api/devtools/verify-email/',
                data={'code': '999999'},
                content_type='application/json',
            )
        ev = EmailVerification.objects.get(user__email='brute@acme.com')
        self.assertEqual(ev.attempts, 3)
        self.assertFalse(ev.is_verified)

    @override_settings(DEBUG=False)
    def test_without_the_dev_bypass_the_code_is_RANDOM_and_never_returned(self):
        """The bypass is a hole in the control that stops domain discovery leaking
        which workspaces exist at a customer. It must be impossible to have on by
        accident: settings gates it on an explicit env var AND DEBUG, and the code
        must never ride back in the response when it is off."""
        r = self._signup(email='prod@acme.com')
        self.assertIsNone(r.json()['dev_code'])
        ev = EmailVerification.objects.get(user__email='prod@acme.com')
        self.assertNotEqual(ev.code, '000000')
        self.assertEqual(len(ev.code), 6)
        self.assertTrue(ev.code.isdigit())

    def test_with_no_email_provider_the_log_carries_the_code_and_never_the_link_token(self):
        """The operator reads the code from the log; logs travel in support bundles, and the
        token alone verifies the address."""
        with self.assertLogs('varic.devtools', level='INFO') as logs:
            self._signup(email='logged@acme.com')
        ev = EmailVerification.objects.get(user__email='logged@acme.com')
        out = '\n'.join(logs.output)
        self.assertIn(f'email verification for logged@acme.com: code={ev.code}', out)
        self.assertNotIn(ev.token, out)

    def test_a_failed_send_still_logs_the_code_so_a_broken_provider_locks_no_one_out(self):
        with (
            mock.patch('devtools.mailer.is_configured', return_value=True),
            mock.patch('devtools.mailer.send_verification_email', return_value=False),
            self.assertLogs('varic.devtools', level='INFO') as logs,
        ):
            self._signup(email='failed@acme.com')
        ev = EmailVerification.objects.get(user__email='failed@acme.com')
        self.assertIn(
            f'email verification for failed@acme.com: code={ev.code}', '\n'.join(logs.output)
        )

    def test_me_reports_verification_so_nothing_has_to_probe_for_it(self):
        """Before this, the only way to learn the state was to RESEND the code — a
        read that destroyed what it read. The Account screen consequently explained an
        API limitation to the user instead of answering the question."""
        self._signup(email='reports@acme.com')
        self.assertFalse(self.client.get('/api/devtools/me/').json()['email_verified'])
        ev = EmailVerification.objects.get(user__email='reports@acme.com')
        self._csrf()
        self.client.post(
            '/api/devtools/verify-email/', data={'code': ev.code}, content_type='application/json'
        )
        self.assertTrue(self.client.get('/api/devtools/me/').json()['email_verified'])

    def test_an_account_predating_verification_is_not_nagged(self):
        """Every account made by hand in admin has no verification row. Reporting
        those as unverified would nag long-standing users about an address nobody ever
        asked them to confirm."""
        old = User.objects.create_user('old_hand', 'old@acme.com', 'pw')
        self.client.force_login(old)
        self.assertTrue(self.client.get('/api/devtools/me/').json()['email_verified'])

    def test_resending_does_not_UN_verify_a_verified_account(self):
        """update_or_create applies `defaults` on UPDATE too, so reissuing wrote
        verified_at=None over a real proof. The bug was worse than a lost email:
        anything that called resend to inspect the state destroyed it."""
        self._signup(email='resend@acme.com')
        ev = EmailVerification.objects.get(user__email='resend@acme.com')
        self._csrf()
        self.client.post(
            '/api/devtools/verify-email/', data={'code': ev.code}, content_type='application/json'
        )
        self.assertTrue(EmailVerification.objects.get(user__email='resend@acme.com').is_verified)
        self._csrf()
        self.client.post('/api/devtools/verify-email/resend/')
        self.assertTrue(
            EmailVerification.objects.get(user__email='resend@acme.com').is_verified,
            'a resend must never clear an existing proof',
        )

    def test_the_bypass_cannot_be_on_without_DEBUG(self):
        """Belt and braces on the setting itself — one env var is one typo away from
        production accepting a fixed code as proof of owning any address on earth."""
        from django.conf import settings as s

        from devtools.api import _email_bypass

        with override_settings(DEBUG=False, VARIC_DEV_EMAIL_CODE='000000'):
            self.assertFalse(_email_bypass(), 'a dev code without DEBUG must never apply')
        with override_settings(DEBUG=True, VARIC_DEV_EMAIL_CODE=''):
            self.assertFalse(_email_bypass(), 'DEBUG alone must never apply a bypass')
        self.assertIsNotNone(s.VARIC_DEV_EMAIL_CODE)


class CustomerApiCsrfTest(TestCase):
    """Session-authed mutations must carry a CSRF token.

    enforce_csrf_checks=True makes the test client behave like a browser being
    driven from another origin: it holds the session cookie but sends no token.
    """

    def setUp(self):
        self.user = User.objects.create_user('csrf_user', 'c@example.com', 'pw')
        workspace_for(self.user)
        self.project = mkproject(
            owner=self.user,
            name='P',
            github_repo='o/r',
        )
        self.csrf_client = Client(enforce_csrf_checks=True)
        self.csrf_client.force_login(self.user)

    def test_cross_site_patch_cannot_mutate_a_project(self):
        """The reshare attack this replaces is gone by construction — a project is IN
        a workspace and ProjectPatch has no field to move it. The CSRF gate on
        mutations still has to hold, so pin it on a field that does exist."""
        resp = self.csrf_client.patch(
            f'/api/devtools/projects/{self.project.id}/',
            data={'name': 'Renamed by an attacker'},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 403, resp.content)
        self.project.refresh_from_db()
        self.assertNotEqual(self.project.name, 'Renamed by an attacker')

    def test_cross_site_delete_cannot_destroy_a_project(self):
        resp = self.csrf_client.delete(f'/api/devtools/projects/{self.project.id}/')
        self.assertEqual(resp.status_code, 403, resp.content)
        self.assertTrue(Project.objects.filter(id=self.project.id).exists())

    def test_cross_site_post_cannot_create_a_workspace(self):
        resp = self.csrf_client.post(
            '/api/devtools/workspaces/',
            data={'name': 'Evil'},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 403, resp.content)
        self.assertFalse(Workspace.objects.filter(name='Evil').exists())

    def test_cross_site_post_cannot_sign_up(self):
        """Signup is auth=None, which makes it the one new unauthenticated mutation
        on this surface — exactly the shape that must not be forgeable."""
        resp = self.csrf_client.post(
            '/api/devtools/signup/',
            data={'email': 'evil@attacker.test', 'password': 'a-long-enough-one'},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 403, resp.content)
        self.assertFalse(User.objects.filter(email='evil@attacker.test').exists())

    def test_safe_reads_still_work_without_a_token(self):
        self.assertEqual(self.csrf_client.get('/api/devtools/projects/').status_code, 200)

    def test_sse_post_endpoints_are_covered_too(self):
        """These are POSTs the SPA issues via raw fetch(), not axios — so they get
        none of the axios xsrf handling and must add the header by hand. Pinned
        here because forgetting it silently breaks chat and ticket extraction while
        every backend test still passes."""
        for path in (
            '/api/devtools/chat/stream/',
            '/api/devtools/chat/extract-tickets/stream/',
            '/api/devtools/chat/dev-consul/',
        ):
            with self.subTest(path=path):
                resp = self.csrf_client.post(
                    f'{path}?project_id={self.project.id}',
                    data={'conversation_id': None, 'message': 'hi'},
                    content_type='application/json',
                )
                self.assertEqual(resp.status_code, 403, f'{path}: {resp.content!r}')

    def test_a_read_seeds_the_token_so_existing_sessions_recover(self):
        """A session created before enforcement has no csrftoken. The first safe
        read must hand one out, or that user is wedged until they log out."""
        resp = self.csrf_client.get('/api/devtools/projects/')
        self.assertIn('csrftoken', resp.cookies)
        token = resp.cookies['csrftoken'].value
        self.assertTrue(token)

        patched = self.csrf_client.patch(
            f'/api/devtools/projects/{self.project.id}/',
            data={'name': 'Renamed'},
            content_type='application/json',
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(patched.status_code, 200, patched.content)
        self.project.refresh_from_db()
        self.assertEqual(self.project.name, 'Renamed')

    def test_cross_site_cannot_log_you_out(self):
        """Nuisance-grade, but it was the last forgeable mutation: any page could
        POST here with your cookie and end your session."""
        fresh = Client(enforce_csrf_checks=True)
        fresh.force_login(self.user)
        resp = fresh.post('/api/devtools/logout/', content_type='application/json')
        self.assertEqual(resp.status_code, 403, resp.content)

    def test_cross_site_cannot_log_you_in_to_someone_elses_account(self):
        """Login CSRF: a hostile page silently signs you into an account it owns,
        so everything you type next lands in its workspace."""
        User.objects.create_user('attacker_owned', 'a@example.com', 'pw12345')
        fresh = Client(enforce_csrf_checks=True)
        resp = fresh.post(
            '/api/devtools/login/',
            data={'email': 'a@example.com', 'password': 'pw12345'},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 403, resp.content)
        self.assertNotIn('_auth_user_id', fresh.session)

    def test_bootstrap_then_login_then_logout_all_succeed(self):
        """The real client flow: GET /csrf/ for a token, then use it. If this breaks,
        nobody can sign in at all."""
        User.objects.create_user('legit', 'l@example.com', 'pw12345')
        c = Client(enforce_csrf_checks=True)

        boot = c.get('/api/devtools/csrf/')
        self.assertEqual(boot.status_code, 200, boot.content)
        token = boot.cookies['csrftoken'].value
        self.assertTrue(token)

        logged_in = c.post(
            '/api/devtools/login/',
            data={'email': 'l@example.com', 'password': 'pw12345'},
            content_type='application/json',
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(logged_in.status_code, 200, logged_in.content)
        self.assertIn('_auth_user_id', c.session)

        # Django rotates the token on login — use the new one, as real clients do.
        rotated = logged_in.cookies['csrftoken'].value
        logged_out = c.post(
            '/api/devtools/logout/', content_type='application/json', HTTP_X_CSRFTOKEN=rotated
        )
        self.assertEqual(logged_out.status_code, 200, logged_out.content)
        self.assertNotIn('_auth_user_id', c.session)

    def test_csrf_bootstrap_needs_no_session(self):
        anon = Client(enforce_csrf_checks=True)
        resp = anon.get('/api/devtools/csrf/')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertIn('csrftoken', resp.cookies)

    def test_login_issues_a_rotated_token_for_the_desktop_proxy_to_capture(self):
        """The desktop orchestrator captures its cloud session from these headers.
        Django rotates the CSRF token on login, so the response must carry the NEW
        one — reusing the pre-login token would 403 on the first mutation."""
        User.objects.create_user('loginer', 'l@example.com', 'pw12345')
        fresh = Client(enforce_csrf_checks=True)
        before = fresh.get('/api/devtools/csrf/').cookies['csrftoken'].value

        resp = fresh.post(
            '/api/devtools/login/',
            data={'email': 'l@example.com', 'password': 'pw12345'},
            content_type='application/json',
            HTTP_X_CSRFTOKEN=before,
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertIn('csrftoken', resp.cookies)
        self.assertTrue(resp.cookies['csrftoken'].value)
        self.assertIn('sessionid', resp.cookies)
