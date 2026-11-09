from django.contrib.auth.models import User
from django.test import TestCase, tag
from django.utils import timezone

from ..factories import (
    mkproject,
    workspace_for,
)
from ..models import (
    WorkspaceMembership,
)


class DevToolsAuthTest(TestCase):
    """Tests for the session-based authentication added in GE-088."""

    def setUp(self):
        self.user = User.objects.create_user('authuser', 'auth@test.com', 'authpass456')

    @tag('desktop')
    def test_unauthenticated_me_returns_401(self):
        """GET /me/ without a valid session must return 401."""
        response = self.client.get('/api/devtools/me/')
        self.assertEqual(response.status_code, 401)

    @tag('desktop')
    def test_unauthenticated_tickets_returns_401(self):
        """GET /tickets/ without a valid session must return 401."""
        response = self.client.get('/api/devtools/tickets/')
        self.assertEqual(response.status_code, 401)

    @tag('desktop')
    def test_login_success_returns_200_with_user_data(self):
        """POST /login/ with correct credentials establishes a session and returns user identity."""
        response = self.client.post(
            '/api/devtools/login/',
            data={'email': 'auth@test.com', 'password': 'authpass456'},
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['username'], 'authuser')
        self.assertEqual(data['email'], 'auth@test.com')
        self.assertIn('id', data)

    @tag('desktop')
    def test_login_bad_credentials_returns_401(self):
        """POST /login/ with wrong password must return 401."""
        response = self.client.post(
            '/api/devtools/login/',
            data={'email': 'auth@test.com', 'password': 'wrongpassword'},
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 401)

    @tag('desktop')
    def test_me_after_login_returns_user_data(self):
        """After successful login, GET /me/ returns current user's id, username, and email."""
        # Log in via the login endpoint to establish a real session cookie
        login_response = self.client.post(
            '/api/devtools/login/',
            data={'email': 'auth@test.com', 'password': 'authpass456'},
            content_type='application/json',
        )
        self.assertEqual(login_response.status_code, 200)

        me_response = self.client.get('/api/devtools/me/')
        self.assertEqual(me_response.status_code, 200)
        data = me_response.json()
        self.assertEqual(data['username'], 'authuser')
        self.assertEqual(data['email'], 'auth@test.com')
        self.assertEqual(data['id'], self.user.id)

    def test_tickets_accessible_after_login(self):
        """GET /tickets/ for the user's project is accessible once they have a valid session."""
        project = mkproject(name='P', github_repo='o/r', owner=self.user)
        self.client.force_login(self.user)
        response = self.client.get(f'/api/devtools/tickets/?project_id={project.id}')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json(), [])


class EmailIsIdentityTest(TestCase):
    """Sign-in is by email address and nothing else.

    The bug this replaces: signup took an address, DERIVED a username from the local
    part, and login matched on username — so an account created through the front
    door could never be signed into with the address the person had just typed.
    """

    def setUp(self):
        self.user = User.objects.create_user(
            'holder@acme.com', 'holder@acme.com', 'a-long-enough-pw'
        )

    def _login(self, **payload):
        self.client.get('/api/devtools/csrf/')
        return self.client.post(
            '/api/devtools/login/', data=payload, content_type='application/json'
        )

    def test_login_by_email(self):
        r = self._login(email='holder@acme.com', password='a-long-enough-pw')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['email'], 'holder@acme.com')
        self.assertIn('_auth_user_id', self.client.session)

    def test_login_by_email_ignores_case(self):
        """A person who capitalises their address on a phone keyboard is the same
        person. Case-sensitivity here reads to them as a wrong password."""
        r = self._login(email='HOLDER@Acme.COM', password='a-long-enough-pw')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['id'], self.user.id)

    def test_surrounding_whitespace_is_not_a_wrong_password(self):
        r = self._login(email='  holder@acme.com ', password='a-long-enough-pw')
        self.assertEqual(r.status_code, 200, r.content)

    def test_wrong_password_is_401(self):
        r = self._login(email='holder@acme.com', password='not-the-password')
        self.assertEqual(r.status_code, 401)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_unknown_email_is_401_and_indistinguishable_from_a_wrong_password(self):
        """Different bodies here would turn the login form into a list of who has an
        account. Both failures must be the same 401 with the same body."""
        missing = self._login(email='nobody@acme.com', password='a-long-enough-pw')
        wrong = self._login(email='holder@acme.com', password='not-the-password')
        self.assertEqual(missing.status_code, 401)
        self.assertEqual(missing.content, wrong.content)

    def test_the_legacy_username_key_is_still_read_as_an_address(self):
        """Desktop shells apply an update on the NEXT launch, so installed builds
        keep POSTing the typed address under `username` for at least one session."""
        r = self._login(username='holder@acme.com', password='a-long-enough-pw')
        self.assertEqual(r.status_code, 200, r.content)

    def test_a_real_username_that_is_not_an_email_does_not_sign_in(self):
        """`legacy_login` has no email, so nothing signs in as it through this
        endpoint — it is reachable only through /admin's ModelBackend. That is the
        deliberate consequence of email-only auth, pinned here so it is not a
        surprise the day someone reports it."""
        User.objects.create_user('legacy_login', '', 'a-long-enough-pw')
        r = self._login(email='legacy_login', password='a-long-enough-pw')
        self.assertEqual(r.status_code, 401)

    def test_an_ambiguous_address_refuses_rather_than_picking_one(self):
        """Unreachable in a healthy database — the unique index below is what makes
        it so, and this test drops that index to reach the guard behind it. Worth
        keeping: without the guard, whoever typed the password gets a coin-flip
        between two real accounts, and is never told."""
        from django.db import connection

        from devtools.auth_backends import EmailBackend

        with connection.cursor() as cur:
            cur.execute('DROP INDEX auth_user_email_ci_uniq')
        twin = User.objects.create_user('twin', 'HOLDER@acme.com', 'a-long-enough-pw')
        self.assertEqual(User.objects.filter(email__iexact='holder@acme.com').count(), 2)
        self.assertIsNone(
            EmailBackend().authenticate(None, email='holder@acme.com', password='a-long-enough-pw'),
            'two accounts on one address must authenticate NEITHER',
        )
        # And not via the endpoint either — login must not fall through to
        # ModelBackend, which would happily match twin.username.
        self.assertEqual(
            self._login(email='holder@acme.com', password='a-long-enough-pw').status_code, 401
        )
        self.assertEqual(twin.email, 'HOLDER@acme.com')

    def test_a_second_account_on_the_same_address_is_rejected_by_the_database(self):
        from django.db import IntegrityError as DBIntegrityError
        from django.db import transaction as db_tx

        with self.assertRaises(DBIntegrityError), db_tx.atomic():
            User.objects.create_user('other', 'HOLDER@ACME.com', 'a-long-enough-pw')

    def test_blank_emails_are_exempt_from_the_uniqueness_index(self):
        """Four local accounts have no address and each owns a project. A plain
        unique index would have rejected every one after the first."""
        User.objects.create_user('blank_one', '', 'a-long-enough-pw')
        User.objects.create_user('blank_two', '', 'a-long-enough-pw')
        self.assertEqual(User.objects.filter(email='').count(), 2)

    def test_signup_sets_username_to_the_email(self):
        self.client.get('/api/devtools/csrf/')
        r = self.client.post(
            '/api/devtools/signup/',
            data={'email': 'Fresh@Acme.com', 'password': 'a-properly-long-one'},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 200, r.content)
        created = User.objects.get(pk=r.json()['id'])
        self.assertEqual(created.username, 'fresh@acme.com')
        self.assertEqual(created.email, 'fresh@acme.com')

    def test_signup_then_login_with_the_address_that_was_typed(self):
        """The whole point. This is what was broken."""
        self.client.get('/api/devtools/csrf/')
        self.client.post(
            '/api/devtools/signup/',
            data={'email': 'roundtrip@acme.com', 'password': 'a-properly-long-one'},
            content_type='application/json',
        )
        self.client.logout()
        r = self._login(email='roundtrip@acme.com', password='a-properly-long-one')
        self.assertEqual(r.status_code, 200, r.content)

    def test_signup_refuses_an_address_a_legacy_username_is_squatting(self):
        """A blank-email account whose username IS an address. Without the check
        this is an IntegrityError on username — a 500 on the front door."""
        User.objects.create_user('squatter@acme.com', '', 'a-long-enough-pw')
        self.client.get('/api/devtools/csrf/')
        r = self.client.post(
            '/api/devtools/signup/',
            data={'email': 'squatter@acme.com', 'password': 'a-properly-long-one'},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 400)
        self.assertIn('already registered', r.json()['detail'])

    def test_signup_refuses_an_address_too_long_to_be_a_username(self):
        self.client.get('/api/devtools/csrf/')
        long_address = 'x' * 145 + '@acme.com'
        r = self.client.post(
            '/api/devtools/signup/',
            data={'email': long_address, 'password': 'a-properly-long-one'},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 400)
        self.assertIn('too long', r.json()['detail'])


class UsernameIsEmailMigrationTest(TestCase):
    """Migration 0089's data step, exercised as the function it is.

    The migration already ran against this database when the test DB was built (on an
    empty auth_user, so it did nothing). These call it again over real rows.
    """

    def _run(self):
        import importlib

        from django.apps import apps as global_apps

        mod = importlib.import_module('devtools.migrations.0089_email_is_identity')
        mod.set_username_to_email(global_apps, None)

    def test_a_derived_username_becomes_the_address(self):
        u = User.objects.create_user('alice', 'alice@example.com', 'pw')
        self._run()
        u.refresh_from_db()
        self.assertEqual(u.username, 'alice@example.com')

    def test_a_mixed_case_address_lands_lowercased(self):
        u = User.objects.create_user('mixed', 'Mixed@Acme.com', 'pw')
        self._run()
        u.refresh_from_db()
        self.assertEqual(u.username, 'mixed@acme.com')

    def test_an_account_with_no_address_keeps_its_username(self):
        """Four such accounts exist locally and each owns a project. Renaming or
        deleting one is data loss; they simply become un-signin-able, which is
        expected because they have no address to sign in with."""
        u = User.objects.create_user('otheruser', '', 'pw')
        self._run()
        u.refresh_from_db()
        self.assertEqual(u.username, 'otheruser')

    def test_duplicates_stop_the_migration_instead_of_being_deleted(self):
        """`migrate` runs unattended in deploy scripts. Nothing on that path may be
        capable of destroying an account, so it refuses and names the address."""
        from django.db import connection

        with connection.cursor() as cur:
            cur.execute('DROP INDEX auth_user_email_ci_uniq')
        User.objects.create_user('dupe_a', 'dupe@acme.com', 'pw')
        User.objects.create_user('dupe_b', 'DUPE@acme.com', 'pw')
        with self.assertRaises(RuntimeError) as caught:
            self._run()
        self.assertIn('dupe@acme.com', str(caught.exception))
        self.assertIn('dedupe_user_emails', str(caught.exception))
        self.assertEqual(User.objects.get(username='dupe_a').username, 'dupe_a')

    def test_an_over_long_address_is_skipped_not_crashed(self):
        long_address = 'y' * 145 + '@acme.com'
        u = User.objects.create(username='longmail', email=long_address)
        self._run()
        u.refresh_from_db()
        self.assertEqual(u.username, 'longmail')

    def test_a_username_another_account_already_holds_is_skipped(self):
        squatter = User.objects.create_user('taken@acme.com', '', 'pw')
        holder = User.objects.create_user('holder', 'taken@acme.com', 'pw')
        self._run()
        holder.refresh_from_db()
        squatter.refresh_from_db()
        self.assertEqual(holder.username, 'holder')
        self.assertEqual(squatter.username, 'taken@acme.com')


class DedupeUserEmailsCommandTest(TestCase):
    """The command the migration defers to. It is the ONLY thing allowed to delete."""

    def _drop_index(self):
        from django.db import connection

        with connection.cursor() as cur:
            cur.execute('DROP INDEX auth_user_email_ci_uniq')

    def _run(self, *args):
        from io import StringIO

        from django.core.management import call_command

        out = StringIO()
        call_command('dedupe_user_emails', *args, stdout=out, stderr=out)
        return out.getvalue()

    def test_reports_and_changes_nothing_without_apply(self):
        self._drop_index()

        User.objects.create_user('kept', 'dupe@acme.com', 'pw', last_login=timezone.now())
        User.objects.create_user('twin', 'DUPE@acme.com', 'pw')
        out = self._run()
        self.assertIn('dupe@acme.com', out)
        self.assertIn('would delete', out)
        self.assertEqual(User.objects.filter(email__iexact='dupe@acme.com').count(), 2)

    def test_apply_keeps_the_account_that_has_signed_in(self):
        self._drop_index()

        kept = User.objects.create_user('kept', 'dupe@acme.com', 'pw', last_login=timezone.now())
        twin = User.objects.create_user('twin', 'DUPE@acme.com', 'pw')
        self._run('--apply')
        self.assertTrue(User.objects.filter(pk=kept.pk).exists())
        self.assertFalse(User.objects.filter(pk=twin.pk).exists())

    def test_with_no_sign_ins_at_all_the_oldest_survives(self):
        self._drop_index()
        first = User.objects.create_user('first', 'dupe@acme.com', 'pw')
        second = User.objects.create_user('second', 'DUPE@acme.com', 'pw')
        self._run('--apply')
        self.assertTrue(User.objects.filter(pk=first.pk).exists())
        self.assertFalse(User.objects.filter(pk=second.pk).exists())

    def test_it_refuses_out_loud_rather_than_deleting_an_account_that_owns_work(self):
        """The failure mode that matters. A twin holding a project is not disposable,
        and a silent skip would surface later as an unexplained migration failure."""
        self._drop_index()
        from django.core.management.base import CommandError

        User.objects.create_user('kept', 'dupe@acme.com', 'pw', last_login=timezone.now())
        twin = User.objects.create_user('twin', 'DUPE@acme.com', 'pw')
        mkproject(owner=twin, name='Twin project', github_repo='o/r')
        with self.assertRaises(CommandError):
            self._run('--apply')
        self.assertTrue(User.objects.filter(pk=twin.pk).exists())

    def test_it_refuses_to_delete_an_account_that_has_ever_signed_in(self):
        self._drop_index()
        from django.core.management.base import CommandError

        now = timezone.now()
        User.objects.create_user('recent', 'dupe@acme.com', 'pw', last_login=now)
        older = User.objects.create_user(
            'older', 'DUPE@acme.com', 'pw', last_login=now - timezone.timedelta(days=5)
        )
        with self.assertRaises(CommandError):
            self._run('--apply')
        self.assertTrue(User.objects.filter(pk=older.pk).exists())

    def test_the_solo_empty_workspace_signup_mints_is_not_ownership(self):
        """Every signup gets its own workspace. Counting that as an asset would mean
        no duplicate is ever disposable — including the two in the live database."""
        self._drop_index()
        kept = User.objects.create_user('kept', 'dupe@acme.com', 'pw')
        twin = User.objects.create_user('twin', 'DUPE@acme.com', 'pw')
        workspace_for(twin)
        self._run('--apply')
        self.assertTrue(User.objects.filter(pk=kept.pk).exists())
        self.assertFalse(User.objects.filter(pk=twin.pk).exists())

    def test_a_shared_workspace_membership_IS_ownership(self):
        self._drop_index()
        from django.core.management.base import CommandError

        other = User.objects.create_user('other', 'other@acme.com', 'pw')
        User.objects.create_user('kept', 'dupe@acme.com', 'pw')
        twin = User.objects.create_user('twin', 'DUPE@acme.com', 'pw')
        shared = workspace_for(other)
        WorkspaceMembership.objects.create(
            workspace=shared,
            user=twin,
            role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        with self.assertRaises(CommandError):
            self._run('--apply')
        self.assertTrue(User.objects.filter(pk=twin.pk).exists())

    def test_a_clean_database_says_so(self):
        out = self._run()
        self.assertIn('No duplicate emails', out)


class CloudSessionEndpointTest(TestCase):
    """GET /cloud-session/ — the signal the SPA's route gate reads before rendering a
    signed-in surface. The desktop orchestrator answers the same path from its varic.ai
    cookie (services/orchestrator/tests/test_cloud_session.py); this is the web half,
    and the one frontend bundle calls it against whichever backend it is pointed at.
    """

    def setUp(self):
        self.user = User.objects.create_user('gateuser', 'gate@test.com', 'gatepass456')

    def test_disconnected_when_signed_out(self):
        response = self.client.get('/api/devtools/cloud-session/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'connected': False})

    def test_connected_after_login(self):
        self.client.force_login(self.user)
        response = self.client.get('/api/devtools/cloud-session/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'connected': True})

    def test_disconnected_again_after_logout(self):
        self.client.force_login(self.user)
        self.client.post('/api/devtools/logout/')
        response = self.client.get('/api/devtools/cloud-session/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'connected': False})

    def test_never_401_in_either_state(self):
        """The gate reads a non-200 as "we could not ask", not "signed out". A 401 for
        the signed-out case would class every signed-out user as an unreachable backend
        and the "Your session ended." notice would never fire."""
        self.assertEqual(self.client.get('/api/devtools/cloud-session/').status_code, 200)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get('/api/devtools/cloud-session/').status_code, 200)

    def test_reports_only_connectedness(self):
        """A pre-auth, cookie-free reporter: it must not leak identity to a caller that
        has not proved one."""
        self.client.force_login(self.user)
        response = self.client.get('/api/devtools/cloud-session/')
        self.assertEqual(set(response.json()), {'connected'})
        self.assertNotIn('gateuser', response.content.decode())
