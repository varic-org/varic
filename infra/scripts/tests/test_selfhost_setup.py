"""What a first install (`varic _setup`, setup_release in infra/scripts/selfhost/release.sh) tells
the operator about email, and how it names the first workspace. Fixture: selfhost_release_base.py.

    python3 -m unittest discover -s infra/scripts/tests -p test_selfhost_setup.py
"""

import os
import unittest

import selfhost_release_base as base
from selfhost_release_base import SETUP_FAKES

DOMAIN = 'setup_release --domain varic.example.com --email ops@example.com'
TRIAL = 'setup_release --trial --ip 203.0.113.7'
NOTE = (
    'RESEND_API_KEY (Resend) or EMAIL_HOST + EMAIL_HOST_USER + EMAIL_HOST_PASSWORD (any SMTP',
    'and DEFAULT_FROM_EMAIL in {env}',
    'sudo varic start',
    'sudo varic logs backend | grep code=',
)


class Setup(base.Release):
    def setup(self, args, **env):
        return self.run_in(self.new, SETUP_FAKES + args, **env)

    def admin_call(self):
        return next(ln for ln in self.lines() if 'bootstrap_admin' in ln)

    # ── email ──
    def test_setup_ends_by_saying_email_is_not_set_up_and_where_the_codes_are(self):
        r = self.setup(TRIAL + ' --box 0')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.count('RESEND_API_KEY'), 1, 'said once')
        end = r.stdout.partition('Next: ')[2]
        for part in NOTE:
            self.assertIn(part.format(env=self.env), end)

    def test_with_a_worker_install_in_between_the_email_note_is_on_both_sides_of_it(self):
        os.makedirs(os.path.join(self.root, 'etc', 'systemd', 'system'))
        r = self.setup(TRIAL + ' --box 1')
        self.assertEqual(r.returncode, 0, r.stderr)
        signin, _, end = r.stdout.partition('Next: ')
        for half in (signin.partition('Sign in as:')[2], end):
            for part in NOTE:
                self.assertIn(part.format(env=self.env), half)

    def test_setup_with_email_already_configured_does_not_say_it_is_missing(self):
        self.installed()
        with open(self.env, 'a') as fh:
            fh.write('RESEND_API_KEY=re_x\nDEFAULT_FROM_EMAIL=varic@example.com\n')
        r = self.setup(DOMAIN + ' --box 0')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn('RESEND_API_KEY', r.stdout)

    def test_setup_with_only_an_smtp_host_does_not_say_email_is_missing(self):
        self.installed()
        with open(self.env, 'a') as fh:
            fh.write('EMAIL_HOST=smtp.example.com\nDEFAULT_FROM_EMAIL=varic@example.com\n')
        r = self.setup(DOMAIN + ' --box 0')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn('Email is not set up', r.stdout)

    # ── the first workspace's name ──
    def test_setup_hands_the_backend_any_name_whole_even_one_that_looks_like_an_option(self):
        for name in ("Dana's Team", '-=Acme=-', '-x', '--'):
            open(self.log, 'w').close()
            r = self.setup(f'{DOMAIN} --box 0 --workspace-name "{name}"')
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(
                self.admin_call().endswith(f'--email ops@example.com --workspace-name={name}'),
                self.admin_call(),
            )

    def test_no_name_or_an_empty_one_keeps_the_default(self):
        for extra in ('', " --workspace-name ''", " --workspace-name '   '"):
            open(self.log, 'w').close()
            r = self.setup(DOMAIN + ' --box 0' + extra)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(self.admin_call().endswith('--email ops@example.com'))

    def test_a_workspace_name_option_with_nothing_after_it_says_so(self):
        r = self.setup(TRIAL + ' --workspace-name')
        self.assertEqual(r.returncode, 1)
        self.assertIn('--workspace-name needs a value', r.stderr)
        self.assertNotIn('line ', r.stderr)

    def test_a_name_over_120_characters_is_refused_before_the_server_is_set_up(self):
        r = self.setup(f'{TRIAL} --workspace-name {"x" * 121}')
        self.assertEqual(r.returncode, 1)
        self.assertIn('at most 120 characters', r.stderr)
        self.assertEqual(self.lines(), [])
        self.assertFalse(os.path.exists(self.env))

    def test_the_limit_is_120_characters_not_bytes_and_ignores_the_spaces_around(self):
        for name in ('é' * 61, '🚀' * 31, 'é' * 120, 'x' * 118 + '    '):
            open(self.log, 'w').close()
            r = self.setup(f'{DOMAIN} --box 0 --workspace-name "{name}"', LC_ALL='C')
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(self.admin_call().endswith(f'--workspace-name={name.strip()}'))
        r = self.setup(f'{DOMAIN} --box 0 --workspace-name {"é" * 121}', LC_ALL='C')
        self.assertEqual(r.returncode, 1)
        self.assertIn('at most 120 characters', r.stderr)
        self.assertNotIn('setlocale', r.stderr)

    def test_a_name_with_a_line_break_or_control_character_is_refused_early(self):
        for name in ("$'Ac\\nme'", "$'Ac\\tme'", "$'Ac\\033[31mme'"):
            r = self.setup(f'{TRIAL} --workspace-name {name}')
            self.assertEqual(r.returncode, 1, name)
            self.assertIn('line break or other control character', r.stderr)
            self.assertEqual(self.lines(), [])


if __name__ == '__main__':
    unittest.main()
