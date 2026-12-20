"""Sign-up names the one workspace it creates, and its address is made from that name.

SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_signup_workspace_name
infra/scripts/backend_tests.sh devtools.tests.test_signup_workspace_name
"""

import secrets
import threading
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import connections
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from .. import mailer
from ..api import workspaces
from ..models import (
    EmailVerification,
    Workspace,
    WorkspaceDomain,
    WorkspaceInvite,
    WorkspaceMembership,
)

PASSWORD = 'a-properly-long-one'


def sign_up(client, email, **body):
    client.get('/api/devtools/csrf/')
    return client.post(
        '/api/devtools/signup/',
        {'email': email, 'password': PASSWORD, **body},
        content_type='application/json',
    )


@override_settings(RESEND_API_KEY='', EMAIL_HOST='', VARIC_SIGNUP='open')
class SignupNamesItsWorkspace(TestCase):
    def _workspace(self, email, **body):
        r = sign_up(Client(), email, **body)
        self.assertEqual(r.status_code, 200, r.content)
        return WorkspaceMembership.objects.get(user__email=email).workspace

    def _assert_refused(self, name):
        r = sign_up(Client(), 'bad@corp.example', workspace_name=name)
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn('workspace name', r.json()['detail'])
        self.assertFalse(User.objects.filter(email='bad@corp.example').exists())

    def test_the_name_and_its_address_are_used_and_no_domain_is_claimed(self):
        ws = self._workspace('a@corp.example', workspace_name='  Acme & Sons  ')
        self.assertEqual((ws.name, ws.slug), ('Acme & Sons', 'acme-sons'))
        self.assertEqual(ws.join_policy, Workspace.JoinPolicy.INVITE_ONLY)
        self.assertFalse(ws.discoverable)
        self.assertFalse(WorkspaceDomain.objects.exists())

    def test_a_blank_name_is_no_name(self):
        for i, body in enumerate(({}, {'workspace_name': None}, {'workspace_name': ' \t '})):
            with self.subTest(body=body):
                ws = self._workspace(f'blank{i}@corp.example', **body)
                self.assertEqual(ws.name, f"blank{i}'s workspace")
                self.assertEqual(ws.slug, f'ws-{ws.created_by_id}')

    def test_an_address_the_name_cannot_have_falls_back(self):
        Workspace.objects.create(name='Taken', slug='taken')
        for i, name in enumerate(('Taken', 'Billing', 'WS 42', 'ws-7-1a2b', '!!!', 'टीम')):
            with self.subTest(name=name):
                ws = self._workspace(f'u{i}@corp.example', workspace_name=name)
                self.assertEqual((ws.name, ws.slug), (name, f'ws-{ws.created_by_id}'))

    def test_every_address_made_from_a_name_is_a_valid_one(self):
        cases = (
            ('Co', 'co-workspace'),
            ('Café Déjà', 'caf-d-j'),
            ('a' * 31 + ' bcd', 'a' * 31),
            ('x' * 120, 'x' * 32),
        )
        for i, (name, slug) in enumerate(cases):
            with self.subTest(name=name):
                ws = self._workspace(f'v{i}@corp.example', workspace_name=name)
                self.assertEqual((ws.name, ws.slug), (name, slug))
                self.assertRegex(ws.slug, workspaces.WORKSPACE_SLUG_RE)

    def test_a_name_too_long_or_with_control_characters_makes_no_account(self):
        for name in ('x' * 121, 'Acme\nBcc: all@corp.example', 'Ac\x00me'):
            with self.subTest(name=name):
                self._assert_refused(name)

    def test_a_redeemed_invite_ignores_the_name(self):
        owner = User.objects.create_user('owner@corp.example', 'owner@corp.example', 'pw')
        team = Workspace.objects.create(name='Team', slug='team', created_by=owner)
        invite = WorkspaceInvite.objects.create(
            workspace=team,
            email='in@corp.example',
            token=secrets.token_urlsafe(32),
            created_by=owner,
            expires_at=timezone.now() + timedelta(days=7),
        )
        for name in ('Mine', 'x' * 121):
            with (
                self.subTest(name=name[:5]),
                patch.object(WorkspaceInvite, 'is_usable', lambda _: True),
            ):
                User.objects.filter(email='in@corp.example').delete()
                WorkspaceInvite.objects.filter(pk=invite.pk).update(accepted_at=None)
                ws = self._workspace(
                    'in@corp.example', workspace_name=name, invite_token=invite.token
                )
                self.assertEqual(ws, team)
                self.assertEqual(Workspace.objects.count(), 1)

    def test_signing_up_again_and_a_resent_code_leave_one_workspace(self):
        client = Client()
        self.assertEqual(
            sign_up(client, 'once@corp.example', workspace_name='Acme').status_code, 200
        )
        self.assertEqual(client.post('/api/devtools/verify-email/resend/').status_code, 200)
        again = sign_up(Client(), 'once@corp.example', workspace_name='Other')
        self.assertEqual(again.status_code, 400)
        code = EmailVerification.objects.get(user__email='once@corp.example').code
        r = client.post(
            '/api/devtools/verify-email/', {'code': code}, content_type='application/json'
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(list(Workspace.objects.values_list('name', flat=True)), ['Acme'])

    def test_a_failed_sign_up_leaves_nothing_and_its_retry_makes_one(self):
        with patch.object(workspaces, 'create_workspace_with_owner', side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                sign_up(Client(), 'retry@corp.example', workspace_name='Acme')
        self.assertFalse(User.objects.exists())
        self.assertEqual(self._workspace('retry@corp.example', workspace_name='Acme').slug, 'acme')
        self.assertEqual(Workspace.objects.count(), 1)

    def test_the_named_workspace_is_the_first_one_to_everything_that_asks(self):
        ws = self._workspace('boss@corp.example', workspace_name='Acme')
        self.assertEqual(workspaces.ensure_first_workspace(ws.created_by), ws)
        call_command('bootstrap_admin', email='boss@corp.example', verbosity=0)
        self.assertEqual(Workspace.objects.count(), 1)

    def test_the_name_is_text_in_the_invitation_mail(self):
        client = Client()
        r = sign_up(client, 'mail@corp.example', workspace_name='<b>Acme</b> & "Co"')
        self.assertEqual(r.status_code, 200, r.content)
        EmailVerification.objects.update(verified_at=timezone.now())
        ws = Workspace.objects.get()
        with patch.object(mailer, 'send_email', return_value=True) as send:
            r = client.post(
                f'/api/devtools/workspaces/{ws.id}/invitations/',
                {'emails': ['new@corp.example']},
                content_type='application/json',
            )
        self.assertEqual(r.status_code, 200, r.content)
        _, subject, html = send.call_args.args
        self.assertIn('<b>Acme</b> & "Co"', subject)
        self.assertNotIn('<b>', html)
        self.assertIn('&lt;b&gt;Acme&lt;/b&gt; &amp; &quot;Co&quot;', html)


@override_settings(RESEND_API_KEY='', EMAIL_HOST='', VARIC_SIGNUP='open')
class SignupsAtOnceWithOneName(TransactionTestCase):
    def test_both_succeed_and_one_gets_the_address(self):
        # Both hold at the insert, so neither can have seen the other's address.
        together, real, got = threading.Barrier(2), workspaces.create_workspace_with_owner, {}

        def insert(user, name, slug, **kw):
            if slug == 'acme':
                try:
                    together.wait(2)
                except threading.BrokenBarrierError:
                    pass  # SQLite lets one writer in at a time: the other is still outside
            return real(user, name, slug, **kw)

        def post(email):
            try:
                got[email] = sign_up(Client(), email, workspace_name='Acme').status_code
            finally:
                connections.close_all()

        emails = ('one@corp.example', 'two@corp.example')
        with patch.object(workspaces, 'create_workspace_with_owner', insert):
            threads = [threading.Thread(target=post, args=(e,)) for e in emails]
            for t in threads:
                t.start()
            for t in threads:
                t.join(30)
        self.assertEqual(got, dict.fromkeys(emails, 200))
        rows = {w.slug: w for w in Workspace.objects.all()}
        self.assertEqual([w.name for w in rows.values()], ['Acme', 'Acme'])
        (other,) = set(rows) - {'acme'}
        self.assertEqual(other, f'ws-{rows[other].created_by_id}')
