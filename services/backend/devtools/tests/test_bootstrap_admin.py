"""R442: `bootstrap_admin` yields exactly one verified staff user with a workspace and is
safe to re-run.

    infra/scripts/backend_tests.sh devtools.tests.test_bootstrap_admin
"""

import io
from unittest import mock

from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from ..models import EmailVerification, WorkspaceMembership

STRONG = 'correct-horse-battery-staple-42'


def run(*args, stdin=None):
    out = io.StringIO()
    with mock.patch('sys.stdin', io.StringIO(stdin or '')):
        call_command('bootstrap_admin', *args, stdout=out)
    return out.getvalue()


class BootstrapAdminTest(TestCase):
    def assert_one_admin(self, email):
        users = User.objects.filter(email__iexact=email)
        self.assertEqual(users.count(), 1)
        u = users.get()
        self.assertTrue(u.is_staff and u.is_superuser and u.is_active)
        self.assertTrue(EmailVerification.objects.get(user=u).is_verified)
        self.assertEqual(
            WorkspaceMembership.objects.filter(
                user=u,
                role=WorkspaceMembership.Role.OWNER,
                status=WorkspaceMembership.Status.ACTIVE,
            ).count(),
            1,
        )
        return u

    def test_r442_creates_verified_staff_user_with_workspace_and_prints_password_once(self):
        out = run('--email', 'Admin@Example.com')
        u = self.assert_one_admin('admin@example.com')
        self.assertEqual(u.email, 'admin@example.com')
        self.assertEqual(u.username, 'admin@example.com')
        line = next(ln for ln in out.splitlines() if ln.startswith('password: '))
        password = line.removeprefix('password: ')
        self.assertGreaterEqual(len(password), 20)
        self.assertEqual(out.count(password), 1)
        self.assertEqual(authenticate(email='admin@example.com', password=password), u)

    def test_r442_rerun_is_a_noop_that_keeps_the_password(self):
        run('--email', 'admin@example.com', '--password-stdin', stdin=STRONG + '\n')
        out = run('--email', 'admin@example.com')
        u = self.assert_one_admin('admin@example.com')
        self.assertIn('already exists', out)
        self.assertNotIn('password: ', out)
        self.assertTrue(u.check_password(STRONG))

    def test_r442_reset_password_changes_it(self):
        run('--email', 'admin@example.com', '--password-stdin', stdin=STRONG + '\n')
        out = run('--email', 'admin@example.com', '--reset-password')
        u = self.assert_one_admin('admin@example.com')
        password = next(ln for ln in out.splitlines() if ln.startswith('password: ')).removeprefix(
            'password: '
        )
        self.assertFalse(u.check_password(STRONG))
        self.assertTrue(u.check_password(password))

    def test_r442_password_from_stdin_is_used_and_never_printed(self):
        out = run('--email', 'admin@example.com', '--password-stdin', stdin=STRONG + '\n')
        u = self.assert_one_admin('admin@example.com')
        self.assertTrue(u.check_password(STRONG))
        self.assertNotIn(STRONG, out)
        self.assertNotIn('password: ', out)

    def test_weak_or_empty_stdin_password_is_refused(self):
        for bad in ('', 'short'):
            with self.assertRaises(CommandError):
                run('--email', 'admin@example.com', '--password-stdin', stdin=bad)
        self.assertFalse(User.objects.filter(email__iexact='admin@example.com').exists())

    def test_r442_existing_email_in_other_case_is_reused_and_promoted(self):
        existing = User.objects.create_user('Admin@Example.com', 'Admin@Example.com', STRONG)
        out = run('--email', 'admin@example.com')
        u = self.assert_one_admin('admin@example.com')
        self.assertEqual(u.pk, existing.pk)
        self.assertTrue(u.check_password(STRONG))
        self.assertIn('already exists', out)

    def test_legacy_username_squatting_the_address_is_reused(self):
        squatter = User.objects.create_user('admin@example.com', '', STRONG)
        run('--email', 'admin@example.com')
        self.assertEqual(User.objects.filter(username__iexact='admin@example.com').count(), 1)
        self.assertEqual(User.objects.get(pk=squatter.pk).is_superuser, True)

    def test_ambiguous_address_is_refused(self):
        # The CI unique index forbids two emails; a legacy username can still collide.
        User.objects.create_user('admin@example.com', '', STRONG)
        User.objects.create_user('b', 'ADMIN@example.com', STRONG)
        with self.assertRaises(CommandError):
            run('--email', 'admin@example.com')
        self.assertFalse(User.objects.filter(is_superuser=True).exists())

    def test_invalid_email_is_refused(self):
        with self.assertRaises(CommandError):
            run('--email', 'not-an-address')
