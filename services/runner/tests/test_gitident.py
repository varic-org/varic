"""A worker's own commit is never authored by the OS account at the machine's hostname.

The agent runs `git commit` itself. On a machine with no git identity git invents one
(`<login>@<hostname>.local`), which is what a real Gemini ticket committed as on
2026-10-06 while the runner's own commits there said `varic-runner`. Every worker, on
every CLI, now gets the missing half filled the way the runner fills it for itself.

Run: python3 -m unittest runner.tests.test_gitident
"""

import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from runner import main  # noqa: E402

gitident = main._gitident_mod


class MissingIdentityTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix='ident-home-')
        self.repo = tempfile.mkdtemp(prefix='ident-repo-')
        env = {'HOME': self.home, 'PATH': os.environ['PATH'], 'GIT_CONFIG_NOSYSTEM': '1'}
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        subprocess.run(['git', 'init', '-q', self.repo], check=True)

    def _config(self, key, value):
        subprocess.run(['git', '-C', self.repo, 'config', key, value], check=True)

    def test_no_identity_at_all_gets_the_runners(self):
        self.assertEqual(
            gitident.missing_identity_env(self.repo),
            {
                'GIT_AUTHOR_NAME': 'varic-runner',
                'GIT_COMMITTER_NAME': 'varic-runner',
                'GIT_AUTHOR_EMAIL': 'runner@varic.ai',
                'GIT_COMMITTER_EMAIL': 'runner@varic.ai',
            },
        )

    def test_a_configured_person_still_authors_their_own_commit(self):
        self._config('user.name', 'Ada')
        self._config('user.email', 'ada@example.invalid')
        self.assertEqual(gitident.missing_identity_env(self.repo), {})

    def test_only_the_missing_half_is_filled(self):
        self._config('user.name', 'Ada')
        self.assertEqual(
            gitident.missing_identity_env(self.repo),
            {'GIT_AUTHOR_EMAIL': 'runner@varic.ai', 'GIT_COMMITTER_EMAIL': 'runner@varic.ai'},
        )

    def test_the_commit_a_worker_makes_carries_it(self):
        env = {**os.environ, **gitident.missing_identity_env(self.repo)}
        subprocess.run(
            ['git', '-C', self.repo, 'commit', '-q', '--allow-empty', '-m', 'x'],
            env=env,
            check=True,
        )
        who = subprocess.run(
            ['git', '-C', self.repo, 'log', '-1', '--format=%an <%ae> / %cn <%ce>'],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        self.assertEqual(who, 'varic-runner <runner@varic.ai> / varic-runner <runner@varic.ai>')

    def test_every_worker_gets_it_whatever_cli_runs_the_model(self):
        seen = {}

        def fake_run_model(**kw):
            seen.update(kw['base_env'])
            return mock.Mock(lines=[])

        ticket = {'id': 'T-1', 'raw_markdown': 'do it', 'type': 'backend'}
        subprocess.run(
            ['git', '-C', self.repo, 'commit', '-q', '--allow-empty', '-m', 'base'],
            env={**os.environ, **gitident.missing_identity_env(self.repo)},
            check=True,
        )
        for model in ('claude-sonnet-5-5', 'gpt-6.1-terra', 'gemini-4-hydrogen'):
            seen.clear()
            with (
                mock.patch.object(main, 'run_model', fake_run_model),
                mock.patch.object(main, 'CONTEXT_PACK', '0'),
            ):
                main._run_worker(ticket, '', self.repo, 'http://x', 'tok', None, model)
            self.assertEqual(seen.get('GIT_AUTHOR_NAME'), 'varic-runner', model)
            self.assertEqual(seen.get('GIT_COMMITTER_EMAIL'), 'runner@varic.ai', model)


if __name__ == '__main__':
    unittest.main()
