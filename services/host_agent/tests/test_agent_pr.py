"""open_pull_request on the worker: Varic names the branch, the worker pushes the folder's HEAD
there from a bare repository of its own (never from the agent's folder, whose config the agent
wrote), and Varic opens the pull request.

Run from services/:
    python -m unittest host_agent.tests.test_agent_pr -v
"""

import os
import subprocess
import tempfile
import unittest
from unittest import mock

from host_agent import agent_pr
from host_agent import executor_git as git


def _sh(cwd, *args):
    return subprocess.run(
        ['git', '-C', cwd, *args], check=True, capture_output=True, text=True
    ).stdout


class _Asked:
    def __init__(self, plan):
        self.plan, self.calls = plan, []

    def __call__(self, tool, args):
        self.calls.append((tool, args))
        return self.plan if args.get('step') == 'plan' else {'text': 'Opened'}


class PushTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix='agent-')
        _sh(self.folder, 'init', '-q')
        with open(os.path.join(self.folder, 'a.txt'), 'w') as fh:
            fh.write('hi')
        _sh(self.folder, 'add', '.')
        _sh(self.folder, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'UF-1 hi')
        # The agent's own config names a helper that would leak the token: never consulted.
        _sh(self.folder, 'config', 'credential.helper', '!echo leaked >&2; false')
        self.remote = tempfile.mkdtemp(prefix='remote-')
        _sh(self.remote, 'init', '-q', '--bare')
        real = git._git

        def to_local(root, args, timeout, *, protocols=(), auth=None):
            if args[0] == 'push':
                args = [*args[:-2], self.remote, args[-1]]
                protocols = ('file',)
            return real(root, args, timeout, protocols=protocols, auth=auth)

        p = mock.patch.object(git, '_git', to_local)
        p.start()
        self.addCleanup(p.stop)

    def spec(self, folder=None):
        return {'workdir': folder or self.folder, 'github_repo': 'acme/web', 'github_token': 'tok'}

    def test_head_lands_on_the_named_branch_with_the_turns_own_token(self):
        plan = {'text': '', 'plan': {'repo': 'acme/web', 'branch': 'fix/UF-1-hi'}}
        ask = _Asked(plan)
        with mock.patch.object(git, 'credential', wraps=git.credential) as cred:
            out = agent_pr.call(ask, self.spec(), 'mcp__varic__open_pull_request', {'title': 'hi'})
        self.assertEqual(out, {'text': 'Opened'})
        cred.assert_called_once_with('tok')
        self.assertEqual([a['step'] for _, a in ask.calls], ['plan', 'open'])
        self.assertEqual(ask.calls[1][1]['branch'], 'fix/UF-1-hi')
        self.assertEqual(
            _sh(self.remote, 'rev-parse', 'refs/heads/fix/UF-1-hi'), _sh(self.folder, 'rev-parse', 'HEAD')
        )  # fmt: skip

    def test_another_repo_pushes_from_its_clone_under_repos(self):
        other = os.path.join(self.folder, '.repos', 'acme__api')
        os.makedirs(other)
        _sh(other, 'init', '-q')
        _sh(
            other,
            '-c',
            'user.name=t',
            '-c',
            'user.email=t@t',
            'commit',
            '-q',
            '--allow-empty',
            '-m',
            'x',
        )
        ask = _Asked({'text': '', 'plan': {'repo': 'acme/api', 'branch': 'fix/x'}})
        agent_pr.call(ask, self.spec(), 'open_pull_request', {'title': 'x', 'repo': 'acme/api'})
        self.assertEqual(
            _sh(self.remote, 'rev-parse', 'refs/heads/fix/x'), _sh(other, 'rev-parse', 'HEAD')
        )

    def test_no_token_on_this_worker_pushes_nothing(self):
        ask = _Asked({'text': '', 'plan': {'repo': 'acme/web', 'branch': 'b'}})
        out = agent_pr.call(ask, {**self.spec(), 'github_token': ''}, 'open_pull_request', {})
        self.assertIn('no GitHub credential', out['error'])
        self.assertEqual(len(ask.calls), 1)

    def test_a_folder_that_is_not_a_repository_is_said(self):
        plan = {'text': '', 'plan': {'repo': 'acme/web', 'branch': 'b'}}
        ask = _Asked(plan)
        out = agent_pr.call(ask, self.spec(tempfile.mkdtemp()), 'open_pull_request', {'title': 'x'})
        self.assertIn('not a git repository', out['error'])
        self.assertEqual(len(ask.calls), 1)


class RouteTest(unittest.TestCase):
    def test_other_tools_and_refusals_go_straight_through(self):
        ask = _Asked({'error': 'give issue'})
        self.assertEqual(
            agent_pr.call(ask, {'workdir': '/nowhere'}, 'open_pull_request', {}),
            {'error': 'give issue'},
        )
        self.assertEqual(
            agent_pr.call(ask, {'workdir': '/nowhere'}, 'github', {'path': '/'}), {'text': 'Opened'}
        )


if __name__ == '__main__':
    unittest.main()
