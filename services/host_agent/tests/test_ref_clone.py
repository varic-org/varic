"""Run: PYTHONPATH=services python -m unittest host_agent.tests.test_ref_clone -v"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from host_agent import config, executor, executor_git, ref_clone, runner_child
from host_agent.main import Agent
from host_agent.tests.test_agent import DOCKER, FakeClient
from setup_engine import container


def _git(cwd, *args):
    env = {**os.environ, 'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_NOSYSTEM': '1'}
    out = subprocess.run(
        ['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *args],
        cwd=cwd,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    return out.stdout.strip()


class RefCloneTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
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
        self.root = executor.ref_root(self.ws)(7)
        patcher = mock.patch.object(executor_git, 'SYNC_PROTOCOLS', ('file',))
        patcher.start()
        self.addCleanup(patcher.stop)
        remote = mock.patch.object(ref_clone, '_remote', lambda repo: str(self.origin))
        remote.start()
        self.addCleanup(remote.stop)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def unit(self, kind, **kw):
        return {'work_id': 5, 'kind': kind, 'project_id': 7, 'github_repo': 'o/acme', **kw}

    def test_a_clone_lands_where_the_executor_reads_and_reports_its_commit(self):
        client = FakeClient()
        payload = ref_clone.run(self.cfg, client, self.unit('clone', ref='main'), None)
        self.assertTrue(payload['ok'], payload)
        self.assertEqual(payload['detail']['head'], _git(self.origin, 'rev-parse', 'HEAD'))
        self.assertEqual(client.posted, [(5, payload)])
        read = executor.execute(
            'read',
            {'project_id': 7, 'path': 'app.py'},
            root_resolver=executor.ref_root(self.ws),
            assigned={7},
        )
        self.assertIn('print("hi")', read['data']['text'])

    def test_a_second_clone_refreshes_the_copy(self):
        ref_clone.run(self.cfg, FakeClient(), self.unit('clone', ref='main'), None)
        (self.origin / 'app.py').write_text('print("bye")\n')
        _git(self.origin, 'commit', '-q', '-am', 'second')
        payload = ref_clone.run(self.cfg, FakeClient(), self.unit('clone', ref='main'), None)
        self.assertEqual(payload['detail']['head'], _git(self.origin, 'rev-parse', 'HEAD'))
        self.assertIn('bye', (self.root / 'app.py').read_text())

    def test_a_missing_branch_is_a_named_failure_not_the_default_branch(self):
        payload = ref_clone.run(self.cfg, FakeClient(), self.unit('clone', ref='nope'), None)
        self.assertFalse(payload['ok'])
        self.assertEqual(payload['error_kind'], 'clone_failed')
        self.assertIn('`nope` does not exist on origin', payload['error'])

    def test_a_failed_copy_says_git_s_reason_for_varic_to_name(self):
        client = FakeClient()
        with mock.patch.object(ref_clone, '_remote', lambda repo: f'{self.origin}-gone'):
            payload = ref_clone.run(self.cfg, client, self.unit('clone', ref='main'), None)
        self.assertFalse(payload['ok'])
        self.assertEqual(payload['error_kind'], 'clone_failed')
        self.assertIn('origin-gone', payload['error'])

    def test_a_first_copy_that_fails_leaves_no_skeleton_behind(self):
        with mock.patch.object(ref_clone, '_remote', lambda repo: f'{self.origin}-gone'):
            ref_clone.run(self.cfg, FakeClient(), self.unit('clone', ref='main'), None)
        self.assertFalse(self.root.exists())
        self.assertEqual(list(self.ws.glob('projects/*/ref')), [])
        self.assertEqual(list(self.ws.glob('projects/*')), [])

    def test_a_refresh_that_fails_keeps_the_copy_it_had(self):
        ref_clone.run(self.cfg, FakeClient(), self.unit('clone', ref='main'), None)
        payload = ref_clone.run(self.cfg, FakeClient(), self.unit('clone', ref='nope'), None)
        self.assertFalse(payload['ok'])
        self.assertIn('hi', (self.root / 'app.py').read_text())

    def _copies(self, project_id=7, repo='o-acme'):
        mirror = Path(container.mirror_path(str(self.ws), project_id=project_id))
        wt = Path(container.workspace_path(str(self.ws), project_id=project_id, work_id=9))
        clone = self.repos / repo
        merge = self.home / '.varic' / 'stream-worktrees-w5' / f'merge-{project_id}'
        for d in (
            mirror,
            wt,
            clone / '.git' / 'worktrees' / 'm',
            self.repos / '.deps-meta' / repo,
            merge,
        ):
            d.mkdir(parents=True, exist_ok=True)
        (wt / 'app.py').write_text('code')
        (clone / 'app.py').write_text('code')
        (merge / '.git').write_text(f'gitdir: {clone}/.git/worktrees/m\n')
        said = [
            self.home / '.claude' / 'projects' / re.sub('[^A-Za-z0-9]', '-', str(d))
            for d in (clone, merge)
        ]
        for d in said:
            d.mkdir(parents=True, exist_ok=True)
            (d / 'session.jsonl').write_text('{"content": "code"}')
        return [mirror, wt, clone, self.repos / '.deps-meta' / repo, merge, *said]

    def test_purge_leaves_no_copy_of_the_code_in_any_root(self):
        self.repos = self.tmp / 'runners' / 'repos'
        self.home = self.tmp / 'home'
        ref_clone.run(self.cfg, FakeClient(), self.unit('clone', ref='main'), self.launcher())
        copies = [self.root, *self._copies()]
        other = self._copies(project_id=8, repo='o-other')

        client = FakeClient()
        with mock.patch.dict(os.environ, {'HOME': str(self.home)}):
            payload = ref_clone.run(self.cfg, client, self.unit('purge'), self.launcher())
        self.assertEqual(payload, {'ok': True})
        self.assertEqual([str(p) for p in copies if p.exists()], [])
        self.assertEqual([str(p) for p in other if not p.exists()], [], 'another project lost code')
        self.assertEqual(client.posted, [(5, {'ok': True})])

    def test_purge_keeps_the_runner_clone_another_project_here_still_uses(self):
        self.repos = self.tmp / 'runners' / 'repos'
        self.home = self.tmp / 'home'
        ref_clone.run(self.cfg, FakeClient(), self.unit('clone', ref='main'), self.launcher())
        ref_clone.run(
            self.cfg,
            FakeClient(),
            {**self.unit('clone', ref='main'), 'project_id': 8},
            self.launcher(),
        )
        self._copies()
        with mock.patch.dict(os.environ, {'HOME': str(self.home)}):
            payload = ref_clone.run(self.cfg, FakeClient(), self.unit('purge'), self.launcher())
        self.assertEqual(payload, {'ok': True})
        self.assertFalse(self.root.exists())
        self.assertTrue((self.repos / 'o-acme' / 'app.py').exists())

    def test_the_helper_refuses_anything_but_one_plain_name(self):
        repos = self.tmp / 'r'
        (repos / 'keep').mkdir(parents=True)
        env = {'PATH': os.environ['PATH'], 'HOME': str(self.tmp), 'VARIC_REPOS_DIR': str(repos)}
        for bad in ('..', '.', '../r', 'a/b', '-rf', '', 'a..b'):
            done = subprocess.run(
                ['/bin/sh', runner_child.PURGE_SCRIPT, bad], env=env, capture_output=True
            )
            self.assertEqual(done.returncode, 2, bad)
        done = subprocess.run(['/bin/sh', runner_child.PURGE_SCRIPT, 'a', 'b'], env=env)
        self.assertEqual(done.returncode, 2)
        self.assertTrue((repos / 'keep').is_dir())

    def launcher(self):
        return runner_child.SubprocessLauncher(str(self.tmp / 'runners'), ['true'])

    def test_the_box_runs_the_helper_as_the_runner_user_with_one_argument(self):
        with mock.patch.object(subprocess, 'run') as run:
            run.return_value = subprocess.CompletedProcess([], 0, '', '')
            self.assertEqual(runner_child.SystemdLauncher().purge_repo('o-acme'), [])
        self.assertEqual(
            run.call_args.args[0],
            [
                'sudo',
                '-n',
                '-u',
                'varic-runner',
                '/opt/varic-box/runner/bin/varic-box-purge',
                'o-acme',
            ],
        )

    def test_the_runner_clone_name_matches_the_runner_s_own(self):
        for repo in ('o/acme', 'https://github.com/o/acme.git', 'git@github.com:o/acme.git'):
            self.assertEqual(ref_clone.repo_slug(repo), 'o-acme')

    def test_the_agent_asks_for_moves_and_runs_them_without_a_container(self):
        client = FakeClient([self.unit('clone', ref='main')])
        asked = []
        take = client.next_work
        client.next_work = lambda kinds: asked.append(kinds) or take(kinds)
        agent = Agent(self.cfg, client=client, runtime=DOCKER)
        with mock.patch('host_agent.work.run_unit') as setup_unit:
            self.assertTrue(agent.tick())
            for thread in agent._setups:
                thread.join(60)
        setup_unit.assert_not_called()
        self.assertEqual(asked, [['setup', 'clone', 'purge']])
        self.assertTrue(client.posted[0][1]['ok'])


if __name__ == '__main__':
    unittest.main()
