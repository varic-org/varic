"""An agent's commits carry Varic's name only where git has none: no config is written, and an
identity the folder or the machine names is kept.

Run from services/:
    python -m unittest agents_core.tests.test_git_identity -v
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from agents_core import git_identity


def _sh(cwd, *args, env=None):
    return subprocess.run(['git', '-C', cwd, *args], check=True, capture_output=True, text=True,
                          env=env).stdout.strip()  # fmt: skip


class IdentityTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix='repo-')
        self.home = tempfile.mkdtemp(prefix='home-')
        _sh(self.folder, 'init', '-q')
        # A machine with no git identity anywhere.
        self.bare = {'PATH': os.environ['PATH'], 'HOME': self.home, 'GIT_CONFIG_NOSYSTEM': '1'}

    def test_a_run_with_no_identity_commits_as_varic_and_writes_no_config(self):
        given = git_identity.env(self.folder, self.bare)
        self.assertEqual(given, git_identity.ENV)
        _sh(self.folder, 'commit', '-q', '--allow-empty', '-m', 'x', env={**self.bare, **given})
        who = _sh(self.folder, 'log', '-1', '--format=%an <%ae> / %cn <%ce>')
        self.assertEqual(who, 'Varic <varic@localhost> / Varic <varic@localhost>')
        self.assertEqual(os.listdir(self.home), [])
        self.assertNotIn('user', Path(self.folder, '.git', 'config').read_text())

    def test_the_folders_own_identity_is_kept(self):
        _sh(self.folder, 'config', 'user.email', 'maya@acme.dev')
        self.assertEqual(git_identity.env(self.folder, self.bare), {})
        self.assertEqual(git_identity.env(self.folder, own_only=True), {})

    def test_the_machines_identity_is_kept_outside_a_sandbox_only(self):
        with open(os.path.join(self.home, '.gitconfig'), 'w') as fh:
            fh.write('[user]\n\temail = maya@acme.dev\n\tname = Maya\n')
        self.assertEqual(git_identity.env(self.folder, self.bare), {})
        # In a sandbox the machine's config is not there: only the folder's own counts.
        self.assertEqual(git_identity.env(self.folder, self.bare, own_only=True), git_identity.ENV)

    def test_an_identity_in_the_environment_is_kept(self):
        seen = {**self.bare, 'GIT_AUTHOR_EMAIL': 'maya@acme.dev'}
        self.assertEqual(git_identity.env(self.folder, seen), {})

    def test_a_sandboxed_run_gets_it_only_when_the_folder_names_none(self):
        from unittest.mock import patch

        from agents_core import sandbox
        from agents_core.harnesses import Pi
        from agents_core.login import Login
        from agents_core.tests.test_agents_sandbox import Rt

        def argv():
            with patch.object(sandbox, 'runtime', return_value=Rt()), \
                    patch.object(sandbox, 'has_image', return_value=True), \
                    patch.object(sandbox, 'relay', side_effect=lambda rt, tag, on: sandbox.relay_names(on)[0]):  # fmt: skip
                box = sandbox.open_box(Login('pi', 'openrouter', {'OPENROUTER_API_KEY': 'k'}), True)
            try:
                agent = {'model': 'm', 'instructions': '', 'effort': '', 'tools': ['read', 'bash'],
                         'workdir': self.folder, 'network': True}  # fmt: skip
                home = tempfile.mkdtemp()
                harness = Pi(['pi'])
                harness.box = box.url
                args, env = harness.spawn_args(agent, box.login, home)
                return box.wrap(args, {**env, **box.login.env}, agent, home, 'n')[0]
            finally:
                box.close()

        self.assertIn('GIT_AUTHOR_EMAIL=varic@localhost', argv())
        self.assertIn('GIT_COMMITTER_NAME=Varic', argv())
        _sh(self.folder, 'config', 'user.email', 'maya@acme.dev')
        self.assertFalse([a for a in argv() if a.startswith(('GIT_AUTHOR', 'GIT_COMMITTER'))])


if __name__ == '__main__':
    unittest.main()
