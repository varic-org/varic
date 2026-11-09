"""Run: PYTHONPATH=services python -m unittest host_agent.tests.test_git_token -v"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from host_agent import config, executor_git, ref_clone, work
from host_agent.tests.test_agent import FakeClient
from host_agent.tests.test_ref_clone import _git

TOKEN = 'ghp_s3cretTOKENvalue'


class GitTokenTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.origin = self.tmp / 'origin'
        self.origin.mkdir()
        _git(self.origin, 'init', '-q', '-b', 'main')
        (self.origin / 'app.py').write_text('print("hi")\n')
        _git(self.origin, 'add', '-A')
        _git(self.origin, 'commit', '-q', '-m', 'first')
        self.ws = self.tmp / 'ws'
        self.cfg = config.Config(
            url='https://uat.varic.ai', token='t' * 8, name='b', workspace_root=str(self.ws)
        )
        for patcher in (
            mock.patch.object(executor_git, 'SYNC_PROTOCOLS', ('file',)),
            mock.patch.object(work, '_remote', lambda repo: str(self.origin)),
            mock.patch.object(ref_clone, '_remote', lambda repo: str(self.origin)),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.argvs, self.envs = [], []
        real = subprocess.run

        def spy(argv, *a, **kw):
            self.argvs.append(list(argv))
            self.envs.append(dict(kw.get('env') or {}))
            return real(argv, *a, **kw)

        patcher = mock.patch.object(executor_git.subprocess, 'run', spy)
        patcher.start()
        self.addCleanup(patcher.stop)

    def unit(self, kind='setup', **kw):
        self.work_id = getattr(self, 'work_id', 4) + 1
        row = {'work_id': self.work_id, 'kind': kind, 'project_id': 7, 'github_repo': 'o/acme'}
        return {**row, **kw}

    def configs_on_disk(self) -> str:
        return ''.join(p.read_text() for p in self.ws.rglob('config') if p.is_file())

    def assertTokenNowhere(self):
        self.assertTrue(self.argvs, 'git was never run')
        for argv in self.argvs:
            self.assertNotIn(TOKEN, ' '.join(argv))
        self.assertNotIn(TOKEN, self.configs_on_disk())
        for env in self.envs:
            self.assertNotIn(TOKEN, str(env))

    def test_the_setup_clone_keeps_the_token_out_of_argv_and_config(self):
        work.checkout(self.cfg, work=self.unit(ref='main'), token=TOKEN)
        work.checkout(self.cfg, work=self.unit(ref='main'), token=TOKEN)
        self.assertTokenNowhere()

    def test_a_failed_fetch_leaves_no_token_behind(self):
        work.checkout(self.cfg, work=self.unit(ref='main'), token=TOKEN)
        shutil.rmtree(self.origin)
        with self.assertRaises(work.CloneFailed):
            work.checkout(self.cfg, work=self.unit(ref='main'), token=TOKEN)
        self.assertTokenNowhere()

    def test_a_mirror_an_older_agent_left_a_token_in_is_scrubbed(self):
        work.checkout(self.cfg, work=self.unit(ref='main'), token=TOKEN)
        mirror = self.ws / '7' / 'mirror.git'
        leaked = f'https://x-access-token:{TOKEN}@github.com/o/acme.git'
        _git(mirror, 'remote', 'set-url', 'origin', leaked)
        work.checkout(self.cfg, work=self.unit(ref='main'), token=TOKEN)
        self.assertNotIn(TOKEN, self.configs_on_disk())

    def test_the_move_clone_keeps_the_token_out_of_argv_and_config(self):
        client = FakeClient()
        client.credential = lambda work_id: {'github_token': TOKEN}
        root = self.ws / 'projects' / '7' / 'ref'
        root.mkdir(parents=True)
        _git(root, 'init', '-q')
        _git(root, 'remote', 'add', 'origin', f'https://x-access-token:{TOKEN}@github.com/o/a')
        self.argvs.clear()
        payload = ref_clone.run(self.cfg, client, self.unit('clone', ref='main'), None)
        self.assertTrue(payload['ok'], payload)
        self.assertTokenNowhere()

    def test_git_asks_askpass_for_the_token_and_no_helper_runs(self):
        """What a real GitHub fetch does when asked to authenticate, minus the network:
        `git credential fill` runs the same helper-then-prompt chain."""
        with executor_git.credential(TOKEN) as auth:
            secret_dir = os.path.dirname(auth['GIT_ASKPASS'])
            self.assertEqual(os.stat(secret_dir).st_mode & 0o777, 0o700)
            out = subprocess.run(
                ['git', *executor_git._HARDEN, 'credential', 'fill'],
                input=b'protocol=https\nhost=github.com\n\n',
                env={'PATH': os.environ['PATH'], **executor_git._ENV, **auth},
                capture_output=True,
                timeout=10,
            )
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn(b'username=x-access-token', out.stdout)
        self.assertIn(f'password={TOKEN}'.encode(), out.stdout)
        self.assertFalse(os.path.exists(secret_dir), 'the token file outlived the fetch')

    def test_with_no_askpass_git_fails_rather_than_prompting_or_asking_a_helper(self):
        out = subprocess.run(
            ['git', *executor_git._HARDEN, 'credential', 'fill'],
            input=b'protocol=https\nhost=github.com\n\n',
            env={'PATH': os.environ['PATH'], **executor_git._ENV},
            capture_output=True,
            timeout=10,
        )
        self.assertNotEqual(out.returncode, 0)
        self.assertIn(b'terminal prompts disabled', out.stderr)


if __name__ == '__main__':
    unittest.main()
