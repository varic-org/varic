"""Revert and Ship of a chat-built workstream on the worker: a step is undone in the chat's
worktree, Ship pushes its HEAD to the workstream's branch (never forced, the token in no
command line or log) and moves the branch in a folder on this computer.

Run from services/:
    python -m unittest host_agent.tests.test_agent_workstream -v
"""

import logging
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agents_core import worktree_git
from host_agent import agent_pr, agent_unit, config, workstream_unit
from host_agent import executor_git as git

from .test_agent_pr import _sh
from .test_agent_unit import FakeClient

TOKEN = 'ghp_secret_token_value'
NAME = '3-1'


class WorkstreamUnitTests(unittest.TestCase):
    def setUp(self):
        self.repo = str(Path(tempfile.mkdtemp(prefix='repo-')).resolve())
        _sh(self.repo, 'init', '-q', '-b', 'main')
        Path(self.repo, 'a.txt').write_text('a\n')
        _sh(self.repo, 'add', '.')
        _sh(self.repo, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'base')
        worktree_git.enter(self.repo, NAME, self.repo)
        self.tree = Path(self.repo) / worktree_git.DIR / NAME
        self.remote = tempfile.mkdtemp(prefix='remote-')
        _sh(self.remote, 'init', '-q', '--bare')
        self.argv, real_git, real_run = [], git._git, subprocess.run

        def to_local(root, args, timeout, *, protocols=(), auth=None):
            if args[0] == 'push':
                args = [*args[:-2], self.remote, args[-1]]
                protocols = ('file',)
            return real_git(root, args, timeout, protocols=protocols, auth=auth)

        def run(argv, **kw):
            self.argv.append([str(a) for a in argv])
            return real_run(argv, **kw)

        for p in (mock.patch.object(git, '_git', to_local),
                  mock.patch.object(subprocess, 'run', run)):  # fmt: skip
            p.start()
            self.addCleanup(p.stop)

    def edit(self, text, message):
        self.tree.joinpath('a.txt').write_text(text)
        return worktree_git.step(self.repo, NAME, message)

    def spec(self, job, **more):
        return {'workstream': {'session': 1, **job}, 'agent_id': 3, 'agent': {'sandbox': False},
                'folder': self.repo, **more}  # fmt: skip

    def run_job(self, job, **more):
        return workstream_unit.run(self.spec(job, **more), self.repo, False)

    def revert(self, made):
        return self.run_job({'op': 'revert', 'before': made['before'], 'after': made['after'],
                             'message': 'Revert: that'})  # fmt: skip

    def test_a_step_is_reverted_and_a_conflict_is_said_plainly(self):
        one = self.edit('a\nb\n', 'add b')
        two = self.edit('a\nB\n', 'change b')
        self.assertEqual(self.revert(one), {'error': worktree_git.CONFLICT})
        done = self.revert(two)['checkpoint']
        self.assertEqual(self.tree.joinpath('a.txt').read_text(), 'a\nb\n')
        self.assertEqual((done['before'], done['all']['additions']), (two['after'], 1))

    def test_a_chat_with_no_worktree_has_nothing_to_ship(self):
        spec = self.spec({'op': 'ship', 'branch': 'feat/x', 'repo': '', 'local': True})
        spec['workstream']['session'] = 9
        self.assertEqual(workstream_unit.run(spec, self.repo, False),
                         {'error': workstream_unit.NO_STEPS})  # fmt: skip

    def test_ship_pushes_head_to_the_branch_and_the_token_is_in_no_command_or_log(self):
        made = self.edit('a\nb\n', 'add b')
        job = {'op': 'ship', 'branch': 'feat/x', 'repo': 'acme/web', 'local': False}
        with (
            self.assertLogs(level=logging.DEBUG) as logs,
            mock.patch.object(git, 'credential', wraps=git.credential) as cred,
        ):
            logging.getLogger().debug('shipping')
            done = self.run_job(job, push_token=TOKEN)
        self.assertEqual(done, {'shipped': {'sha': made['after'], 'pushed': True}})
        cred.assert_called_once_with(TOKEN)
        self.assertEqual(_sh(self.remote, 'rev-parse', 'refs/heads/feat/x').strip(), made['after'])
        self.assertTrue(any('push' in a for a in self.argv))
        self.assertNotIn(TOKEN, repr(self.argv) + repr(logs.output) + repr(done))
        self.assertEqual(_sh(self.repo, 'branch', '--list', 'feat/x'), '')

        again = self.edit('a\nb\nc\n', 'add c')
        self.assertEqual(self.run_job(job, push_token=TOKEN)['shipped']['sha'], again['after'])
        self.assertEqual(_sh(self.remote, 'rev-parse', 'refs/heads/feat/x').strip(), again['after'])

    def test_a_push_that_is_not_a_fast_forward_is_refused_not_forced(self):
        self.edit('a\nb\n', 'add b')
        other = tempfile.mkdtemp()
        _sh(other, 'init', '-q')
        _sh(other, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty',
            '-m', 'theirs')  # fmt: skip
        _sh(other, 'push', '-q', self.remote, 'HEAD:refs/heads/feat/x')
        theirs = _sh(self.remote, 'rev-parse', 'refs/heads/feat/x')
        done = self.run_job({'op': 'ship', 'branch': 'feat/x', 'repo': 'acme/web', 'local': False},
                            push_token=TOKEN)  # fmt: skip
        self.assertTrue(done['error'].startswith('Could not push to feat/x: '))
        self.assertEqual(_sh(self.remote, 'rev-parse', 'refs/heads/feat/x'), theirs)

    def test_with_no_github_ship_moves_the_branch_in_the_folder(self):
        made = self.edit('a\nb\n', 'add b')
        job = {'op': 'ship', 'branch': 'feat/x', 'repo': '', 'local': True}
        self.assertEqual(self.run_job(job), {'shipped': {'sha': made['after'], 'pushed': False}})
        self.assertEqual(_sh(self.repo, 'rev-parse', 'feat/x').strip(), made['after'])
        self.assertEqual(_sh(self.repo, 'branch', '--show-current').strip(), 'main')
        _sh(self.repo, 'checkout', '-q', 'feat/x')
        self.edit('a\nb\nc\n', 'add c')
        self.assertEqual(self.run_job(job), {'error': 'feat/x is checked out in the project '
                                             'folder. Switch away from it first.'})  # fmt: skip

    def test_ship_never_drops_commits_the_person_made_on_the_branch(self):
        self.edit('a\nb\n', 'add b')
        _sh(self.repo, 'checkout', '-q', '-b', 'feat/x')
        Path(self.repo, 'mine.txt').write_text('mine\n')
        _sh(self.repo, 'add', '.')
        _sh(self.repo, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-m', 'mine')
        mine = _sh(self.repo, 'rev-parse', 'HEAD')
        _sh(self.repo, 'checkout', '-q', 'main')
        job = {'op': 'ship', 'branch': 'feat/x', 'repo': '', 'local': True}
        self.assertIn('has commits this workstream does not have', self.run_job(job)['error'])
        self.assertEqual(_sh(self.repo, 'rev-parse', 'feat/x'), mine)

    def test_with_github_a_checked_out_branch_never_fails_the_ship(self):
        _sh(self.repo, 'checkout', '-q', '-b', 'feat/x')
        made = self.edit('a\nb\n', 'add b')
        job = {'op': 'ship', 'branch': 'feat/x', 'repo': 'acme/web', 'local': True}
        self.assertEqual(self.run_job(job, push_token=TOKEN),
                         {'shipped': {'sha': made['after'], 'pushed': True}})  # fmt: skip
        _sh(self.repo, 'checkout', '-q', 'main')
        self.run_job(job, push_token=TOKEN)
        self.assertEqual(_sh(self.repo, 'rev-parse', 'feat/x').strip(), made['after'])

    def test_the_agent_unit_hands_a_workstream_job_to_it(self):
        made = self.edit('a\nb\n', 'add b')
        root = tempfile.mkdtemp()
        cfg = config.Config(url='https://v', token='t' * 8, name='b', workspace_root=root)
        spec = self.spec({'op': 'revert', 'before': made['before'], 'after': made['after'],
                          'message': 'Revert: add b'})  # fmt: skip
        with mock.patch.object(agent_unit, 'turn', side_effect=AssertionError('no model turn')):
            payload = agent_unit.run(
                cfg, FakeClient(spec), {'work_id': 4}, runtime=None, local=True
            )
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['detail']['checkpoint']['all']['files'], [])


class ChatTurnTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.repo = str(Path(tempfile.mkdtemp(prefix='repo-')).resolve())
        _sh(self.repo, 'init', '-q', '-b', 'main')
        self.commit(self.repo, 'base')

    def commit(self, cwd, message):
        _sh(cwd, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty',
            '-m', message)  # fmt: skip
        return _sh(cwd, 'rev-parse', 'HEAD').strip()

    def test_a_turn_starts_on_the_workstreams_branch_and_its_changes_are_one_saved_step(self):
        _sh(self.repo, 'checkout', '-q', '-b', 'mine')
        mine = self.commit(self.repo, 'on mine')
        _sh(self.repo, 'checkout', '-q', 'main')
        cfg = config.Config(url='https://v', token='t' * 8, name='b', workspace_root=self.root)
        agent = {'name': 'B', 'instructions': '', 'model': 'fake', 'provider': 'openrouter',
                 'effort': '', 'tools': ['read'], 'network': True, 'rules': [], 'sandbox': False,
                 'worktree': True}  # fmt: skip
        spec = {'turn_id': 7, 'agent_id': 3, 'project_id': 1, 'session': 1, 'prompt': 'go',
                'history': [], 'agent': agent, 'login': {'provider': 'openrouter', 'key': 'sk-or-x'},
                'github_repo': '', 'github_token': '', 'folder': self.repo, 'checkpoint': True,
                'checkpoint_message': 'add a', 'start': ['mine', 'main']}  # fmt: skip

        def turn(agent, *args, **kw):
            Path(agent['workdir'], 'a.txt').write_text('a\n')
            return 'done', 'ok', '', {}

        with mock.patch.object(agent_unit.turn, 'run', side_effect=turn):
            payload = agent_unit.run(
                cfg, FakeClient(spec), {'work_id': 5}, runtime=None, local=True
            )
        saved = payload['detail']['checkpoint']
        self.assertEqual((saved['before'], saved['all']['before']), (mine, mine))
        self.assertIn('+a', saved['files'][0]['patch'])
        tree = Path(self.repo) / worktree_git.DIR / '3-1'
        self.assertEqual(_sh(tree, 'log', '-1', '--format=%s').strip(), 'add a')

    def test_a_workstreams_turn_gets_the_projects_env_files_and_variables(self):
        Path(self.repo, '.git', 'info', 'exclude').write_text('.env.local\n')
        Path(self.repo, '.env.local').write_text('A=file-value\n')
        cfg = config.Config(url='https://v', token='t' * 8, name='b', workspace_root=self.root)
        agent = {'name': 'B', 'instructions': '', 'model': 'fake', 'provider': 'openrouter',
                 'effort': '', 'tools': ['read'], 'network': True, 'rules': [], 'sandbox': False,
                 'worktree': True}  # fmt: skip
        spec = {'turn_id': 7, 'agent_id': 3, 'project_id': 1, 'session': 1, 'prompt': 'go',
                'history': [], 'agent': agent, 'login': {'provider': 'openrouter', 'key': 'sk-or-x'},
                'github_repo': '', 'github_token': '', 'folder': self.repo, 'checkpoint': True,
                'app_env': {'DB_PASSWORD': 'settings-value', 'NODE_OPTIONS': '-r evil'}}  # fmt: skip
        seen = {}

        def turn(agent, *args, **kw):
            seen.update(agent, file=Path(agent['workdir'], '.env.local').read_text())
            return 'done', 'ok', '', {}

        client = FakeClient(spec)
        with mock.patch.object(agent_unit.turn, 'run', side_effect=turn):
            payload = agent_unit.run(cfg, client, {'work_id': 5}, runtime=None, local=True)
        self.assertEqual(seen['file'], 'A=file-value\n')
        self.assertEqual(seen['app_env'], {'DB_PASSWORD': 'settings-value'})
        self.assertIn('DB_PASSWORD', seen['instructions'])
        self.assertNotIn('settings-value', seen['instructions'])
        self.assertEqual(payload['detail']['checkpoint'], {})

    def test_a_commit_holding_a_copied_env_file_is_not_pushed(self):
        with (
            mock.patch.object(worktree_git, 'leaked', return_value=['.env.local']),
            self.assertRaisesRegex(git.GitError, '.env.local'),
        ):
            agent_pr.push(self.repo, 'o/r', 'b', TOKEN)

    def test_a_clone_is_given_the_workstreams_branch_from_github_when_it_is_there(self):
        clone = tempfile.mkdtemp(prefix='clone-')
        _sh(clone, 'clone', '-q', self.repo, '.')
        _sh(self.repo, 'checkout', '-q', '-b', 'mine')
        mine = self.commit(self.repo, 'on mine')
        with mock.patch.object(git, 'SYNC_PROTOCOLS', ('file',)):
            agent_unit._fetch(clone, ['mine', 'not-there'], TOKEN)
        self.assertEqual(_sh(clone, 'rev-parse', 'refs/remotes/origin/mine').strip(), mine)
        self.assertEqual(worktree_git._start(clone, ['mine']), 'refs/remotes/origin/mine')


if __name__ == '__main__':
    unittest.main()
