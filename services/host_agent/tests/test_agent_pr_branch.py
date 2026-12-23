"""fetch_pull_request and push_to_pull_request on the worker: Varic names the pull request's
branch; the worker brings it into the folder, or pushes the folder's HEAD to it, through a bare
repository of its own with the turn's token. Never forced, and no git login of the machine's.

Run from services/:
    python -m unittest host_agent.tests.test_agent_pr_branch -v
"""

import os
import subprocess
import tempfile
import unittest
from unittest import mock

from host_agent import agent_pr
from host_agent import executor_git as git

WHO = ('-c', 'user.name=t', '-c', 'user.email=t@t')
URL = 'https://github.com/acme/web.git'


def _sh(cwd, *args):
    return subprocess.run(
        ['git', '-C', cwd, *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def _commit(folder, name, text='x'):
    with open(os.path.join(folder, name), 'w') as fh:
        fh.write(text)
    _sh(folder, 'add', '.')
    _sh(folder, *WHO, 'commit', '-qm', name)
    return _sh(folder, 'rev-parse', 'HEAD')


class BranchTest(unittest.TestCase):
    def setUp(self):
        # GitHub: main, and the pull request's branch one commit ahead.
        seed = tempfile.mkdtemp(prefix='seed-')
        _sh(seed, 'init', '-q', '-b', 'main')
        _commit(seed, 'a.txt')
        _sh(seed, 'checkout', '-q', '-b', 'feature/tax')
        self.head = _commit(seed, 'tax.txt')
        self.remote = tempfile.mkdtemp(prefix='remote-')
        _sh(self.remote, 'init', '-q', '--bare')
        _sh(seed, 'push', '-q', self.remote, 'main', 'feature/tax')
        # The agent's folder: a clone that only has main, and no remote that works.
        self.folder = tempfile.mkdtemp(prefix='agent-')
        _sh(self.folder, 'init', '-q', '-b', 'main')
        _sh(self.folder, 'fetch', '-q', self.remote, 'main')
        _sh(self.folder, 'reset', '-q', '--hard', 'FETCH_HEAD')
        _sh(self.folder, 'config', 'credential.helper', '!echo leaked >&2; false')
        real = git._git

        def to_local(root, args, timeout, *, protocols=(), auth=None):
            if URL in args:
                args = [self.remote if a == URL else a for a in args]
                protocols = ('file',)
            return real(root, args, timeout, protocols=protocols, auth=auth)

        p = mock.patch.object(git, '_git', to_local)
        p.start()
        self.addCleanup(p.stop)
        self.spec = {'workdir': self.folder, 'github_repo': 'acme/web', 'github_token': 'tok'}
        self.plan = {'repo': 'acme/web', 'branch': 'feature/tax', 'number': 2, 'note': ''}
        self.calls = []

    def ask(self, tool, args):
        self.calls.append(args)
        return {'text': '', 'plan': self.plan}

    def test_fetch_brings_the_branch_in_and_says_how_to_work_on_it(self):
        self.plan['note'] = 'Ticket key for your commit messages: KAN-7.'
        with mock.patch.object(git, 'credential', wraps=git.credential) as cred:
            out = agent_pr.call(self.ask, self.spec, 'mcp__varic__fetch_pull_request',
                                {'pull_request': '2'})  # fmt: skip
        cred.assert_called_once_with('tok')
        self.assertEqual(self.calls, [{'pull_request': '2', 'step': 'plan'}])
        self.assertEqual(_sh(self.folder, 'rev-parse', 'origin/feature/tax'), self.head)
        self.assertIn('git checkout -B feature/tax origin/feature/tax.', out['text'])
        self.assertTrue(out['text'].endswith('KAN-7.'))
        self.assertEqual(_sh(self.folder, 'rev-parse', '--abbrev-ref', 'HEAD'), 'main')

    def test_push_lands_head_on_the_pull_requests_branch(self):
        agent_pr.call(self.ask, self.spec, 'fetch_pull_request', {'pull_request': '2'})
        _sh(self.folder, 'checkout', '-q', '-B', 'feature/tax', 'origin/feature/tax')
        mine = _commit(self.folder, 'fix.txt')
        out = agent_pr.call(self.ask, self.spec, 'push_to_pull_request', {'pull_request': '2'})
        self.assertEqual(
            out, {'text': f'Pushed {mine} to feature/tax, the branch of pull request #2.'}
        )
        self.assertEqual(_sh(self.remote, 'rev-parse', 'refs/heads/feature/tax'), mine)

    def test_a_branch_that_moved_is_never_forced(self):
        mine = _commit(self.folder, 'fix.txt')  # on main: not a descendant of feature/tax
        out = agent_pr.call(self.ask, self.spec, 'push_to_pull_request', {'pull_request': '2'})
        self.assertIn('Could not push to feature/tax', out['error'])
        self.assertIn('call fetch_pull_request, run git rebase origin/feature/tax', out['error'])
        self.assertLess(len(out['error']), 500)  # the whole answer reaches the agent
        self.assertNotEqual(_sh(self.remote, 'rev-parse', 'refs/heads/feature/tax'), mine)

    def test_a_refusal_or_no_token_does_nothing(self):
        refuse = lambda tool, args: {'error': 'Pull request #2 is closed: nothing is pushed to it.'}  # noqa: E731
        out = agent_pr.call(refuse, self.spec, 'push_to_pull_request', {'pull_request': '2'})
        self.assertIn('is closed', out['error'])
        out = agent_pr.call(self.ask, {**self.spec, 'github_token': ''}, 'fetch_pull_request',
                            {'pull_request': '2'})  # fmt: skip
        self.assertIn('no GitHub credential', out['error'])
        self.assertEqual(_sh(self.remote, 'rev-parse', 'refs/heads/feature/tax'), self.head)


if __name__ == '__main__':
    unittest.main()
