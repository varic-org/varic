"""A push made with the project's connected GitHub token asks NOTHING else for a password.

git asks every configured credential helper before it asks `GIT_ASKPASS`. In a person's own
folder that is their keychain: a stale entry there made the push fail ("Invalid username or
token") or go out as another account, although the project had a working token connected.

Real git, no network: `git credential fill` resolves a credential exactly as a push does.
The folder carries a bogus helper, both spellings (`credential.helper` and the URL-scoped
one `gh auth setup-git` writes). Global and system config are pointed away so the developer's
own helpers are never run.

    PYTHONPATH=services python -m unittest runner.tests.test_token_push_auth -v
"""

import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from runner import main
from runner.delivery import TOKEN_ONLY, deliver_to_github

_STALE = '!f() { echo username=someone-else; echo password=stale-keychain-entry; }; f'


class TokenOnlyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.join(self.tmp.name, 'repo')
        self.env = {
            'PATH': os.environ['PATH'],
            'HOME': self.tmp.name,
            'GIT_CONFIG_GLOBAL': os.devnull,
            'GIT_CONFIG_NOSYSTEM': '1',
            'GIT_TERMINAL_PROMPT': '0',
        }
        subprocess.run(['git', 'init', '-q', self.repo], check=True, env=self.env)
        for key in ('credential.helper', 'credential.https://github.com.helper'):
            subprocess.run(
                ['git', '-C', self.repo, 'config', key, _STALE], check=True, env=self.env
            )

    def _password(self, flags):
        env = {
            **self.env,
            'GIT_ASKPASS': main._write_askpass_script(self.tmp.name),
            'VARIC_GIT_TOKEN': 'the-connected-token',
        }
        out = subprocess.run(
            ['git', '-C', self.repo, *flags, 'credential', 'fill'],
            input='protocol=https\nhost=github.com\n\n',
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(out.returncode, 0, out.stderr)
        return dict(line.split('=', 1) for line in out.stdout.splitlines() if '=' in line)

    def test_without_the_flags_the_folders_helper_answers_first(self):
        """The bug, pinned: this is what the push authenticated with."""
        self.assertEqual(self._password([])['password'], 'stale-keychain-entry')

    def test_with_the_flags_only_the_connected_token_answers(self):
        got = self._password(TOKEN_ONLY)
        self.assertEqual(got['password'], 'the-connected-token')
        self.assertEqual(got['username'], 'x-access-token')

    def test_the_token_is_in_neither_the_flags_nor_the_folders_config(self):
        self._password(TOKEN_ONLY)
        self.assertNotIn('the-connected-token', ' '.join(TOKEN_ONLY))
        with open(os.path.join(self.repo, '.git', 'config')) as fh:
            self.assertNotIn('the-connected-token', fh.read())


class DeliveryUsesThemTests(unittest.TestCase):
    def _deliver(self, has_creds):
        calls = []

        def run(argv, **kwargs):
            calls.append((argv, kwargs.get('env') or {}))
            return subprocess.CompletedProcess(argv, 1, '', 'rejected')

        with tempfile.TemporaryDirectory() as wt, mock.patch('subprocess.run', run):
            deliver_to_github(
                status='done',
                branch='feat/x-j1',
                worktree_path=wt,
                data={},
                ticket_ids=['T-1'],
                delivery_mode='pr',
                is_local_delivery=True,
                pr_base='main',
                has_github_creds=has_creds,
                cred_github_token='the-connected-token' if has_creds else '',
                cred_github_repo='o/r' if has_creds else '',
                cred_default_branch='main',
            )
        return calls

    def test_the_push_clears_configured_helpers_and_keeps_the_token_out_of_argv(self):
        ((argv, env),) = self._deliver(True)
        self.assertEqual(argv[: 1 + len(TOKEN_ONLY)], ['git', *TOKEN_ONLY])
        self.assertIn('push', argv)
        self.assertNotIn('the-connected-token', ' '.join(argv))
        self.assertEqual(env['VARIC_GIT_TOKEN'], 'the-connected-token')

    def test_a_project_with_no_connected_token_runs_no_git_of_ours(self):
        self.assertEqual(self._deliver(False), [])


if __name__ == '__main__':
    unittest.main()
