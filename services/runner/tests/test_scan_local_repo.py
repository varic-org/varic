"""A rulebook scan of the user's own folder reads it and changes nothing in it.

Under VARIC_LOCAL_REPO the scan's root is a folder with somebody's branch, staged and
unstaged edits, untracked files and stashes in it. These tests drive the REAL
`_run_scan_cell` against a REAL temp repo whose `origin` has moved on (so a fetch, a
checkout of the default branch or a fast-forward would each be visible), with a stub
`claude` on PATH that records how it was started, and compare every byte under the folder
-- `.git` included -- before and after.

The last test runs the same baseline with VARIC_LOCAL_REPO off against the same kind of
repo and watches the branch switch: the comparison above can fail.

Everything is under one temp dir, HOME included; the files hold a line of text each.

Run: cd services && python3 -m unittest runner.tests.test_scan_local_repo -v
"""

import hashlib
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from unittest import mock

import runner.main as main
from runner import scan

STUB_CLAUDE = """#!/bin/sh
printf '%s\\n' "$@" > "$SCAN_STUB_ARGV"
pwd > "$SCAN_STUB_CWD"
echo '{"type":"assistant","message":{"content":[{"type":"text","text":"<<<RULEBOOK>>>\\n## tests\\n\\n### location\\n\\nTests live in tests/. Evidence: README.md\\n<<<END>>>"}]}}'
echo '{"type":"result","total_cost_usd":0.0,"num_turns":1}'
"""


def _git(cwd, *args):
    return subprocess.run(
        ['git', '-c', 'user.name=t', '-c', 'user.email=t@example.com', *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _write(path, text):
    with open(path, 'w') as f:
        f.write(text)


def _files(root) -> dict:
    """Every path under `root`, `.git` included: its type, mode and content hash."""
    seen = {}
    for base, dirs, names in os.walk(root):
        for name in dirs + names:
            path = os.path.join(base, name)
            st = os.lstat(path)
            rel = os.path.relpath(path, root)
            if stat.S_ISLNK(st.st_mode):
                seen[rel] = ('link', os.readlink(path))
            elif stat.S_ISDIR(st.st_mode):
                seen[rel] = ('dir', stat.S_IMODE(st.st_mode))
            else:
                with open(path, 'rb') as f:
                    seen[rel] = (
                        'file',
                        stat.S_IMODE(st.st_mode),
                        hashlib.sha256(f.read()).hexdigest(),
                    )
    return seen


def _git_view(repo) -> dict:
    """What `git` says about the folder, asked without writing (`--no-optional-locks`)."""
    return {
        'status': _git(repo, '--no-optional-locks', 'status', '--porcelain'),
        'branch': _git(repo, 'symbolic-ref', '--short', 'HEAD'),
        'head': _git(repo, 'rev-parse', 'HEAD'),
        'stash': _git(repo, 'stash', 'list'),
        'refs': _git(repo, 'for-each-ref'),
    }


class _Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix='varic-scan-local-'))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        home, binhome = os.path.join(self.tmp, 'home'), os.path.join(self.tmp, 'bin')
        os.makedirs(home)
        os.makedirs(binhome)
        _write(os.path.join(binhome, 'claude'), STUB_CLAUDE)
        os.chmod(os.path.join(binhome, 'claude'), 0o755)
        self.argv = os.path.join(self.tmp, 'argv.txt')
        self.cwd = os.path.join(self.tmp, 'cwd.txt')
        env = mock.patch.dict(
            os.environ,
            {
                'HOME': home,
                'TMPDIR': self.tmp,
                'PATH': binhome + os.pathsep + os.environ.get('PATH', ''),
                'GIT_CONFIG_GLOBAL': os.devnull,
                'GIT_CONFIG_NOSYSTEM': '1',
                'SCAN_STUB_ARGV': self.argv,
                'SCAN_STUB_CWD': self.cwd,
            },
        )
        env.start()
        self.addCleanup(env.stop)
        for name in ('ANTHROPIC_API_KEY', 'CLAUDE_CODE_OAUTH_TOKEN', 'VARIC_ALLOW_AMBIENT_AUTH'):
            os.environ.pop(name, None)

        # origin: `main` at one commit; the folder is cloned from it, then origin moves on.
        self.origin = os.path.join(self.tmp, 'origin.git')
        seed = os.path.join(self.tmp, 'seed')
        _git(self.tmp, 'init', '-q', '--bare', '-b', 'main', self.origin)
        _git(self.tmp, 'clone', '-q', self.origin, seed)
        _write(os.path.join(seed, 'README.md'), 'readme\n')
        _write(os.path.join(seed, 'notes.txt'), 'notes\n')
        _git(seed, 'checkout', '-q', '-b', 'main')
        _git(seed, 'add', '-A')
        _git(seed, 'commit', '-q', '-m', 'first')
        _git(seed, 'push', '-q', 'origin', 'main')
        self.repo = os.path.join(self.tmp, 'folder')
        _git(self.tmp, 'clone', '-q', self.origin, self.repo)
        _write(os.path.join(seed, 'README.md'), 'readme\nmoved on upstream\n')
        _git(seed, 'commit', '-q', '-am', 'second')
        _git(seed, 'push', '-q', 'origin', 'main')
        self.upstream = _git(seed, 'rev-parse', 'HEAD')

        for patch in (
            mock.patch.object(main, 'REPO_ROOT', self.repo),
            mock.patch.object(main, '_AUDITOR_PERSONA', 'AUDITOR BODY'),
            mock.patch.object(
                main,
                '_fetch_credentials',
                return_value={'auth_mode': 'subscription', 'oauth_token': 'fake-not-a-token'},
            ),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def work_in_progress(self):
        """A feature branch one commit ahead, a stash, a staged edit, an unstaged edit and
        an untracked file."""
        _git(self.repo, 'checkout', '-q', '-b', 'feature/wip')
        _write(os.path.join(self.repo, 'feature.txt'), 'feature\n')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-q', '-m', 'on the branch')
        _write(os.path.join(self.repo, 'notes.txt'), 'notes\nput away\n')
        _git(self.repo, 'stash', 'push', '-q', '-m', 'put away')
        _write(os.path.join(self.repo, 'feature.txt'), 'feature\nstaged\n')
        _git(self.repo, 'add', 'feature.txt')
        _write(os.path.join(self.repo, 'notes.txt'), 'notes\nnot committed\n')
        _write(os.path.join(self.repo, 'untracked.txt'), 'new, not added\n')

    def scan(self) -> dict:
        """Run the scan cell; the scan-result body it posted."""
        accepted = mock.Mock(status_code=200)
        with mock.patch.object(main.requests, 'post', return_value=accepted) as post:
            scan._run_scan_cell(
                {
                    'scan_id': 'sid-1',
                    'default_branch': 'main',
                    'agent_models': {'auditor': 'claude-sonnet-4-6'},
                },
                'tok',
                'http://x',
                {},
            )
        results = [c for c in post.call_args_list if 'scan-result' in c.args[0]]
        self.assertEqual(len(results), 1)
        return results[0].kwargs['json']

    def started_with(self) -> list:
        with open(self.argv) as f:
            return f.read().splitlines()


class ScanningTheUsersOwnFolder(_Folder):
    def setUp(self):
        super().setUp()
        local = mock.patch.object(main, 'LOCAL_REPO', self.repo)
        local.start()
        self.addCleanup(local.stop)

    def test_nothing_under_the_folder_changes_not_even_inside_dot_git(self):
        self.work_in_progress()
        view, files = _git_view(self.repo), _files(self.repo)
        self.assertEqual(view['branch'], 'feature/wip')
        self.assertIn('untracked.txt', view['status'])

        body = self.scan()

        self.assertTrue(body['ok'], body)
        self.assertEqual(_files(self.repo), files)
        self.assertEqual(_git_view(self.repo), view)
        # origin's newer commit was never fetched into the folder.
        missing = subprocess.run(
            ['git', '-C', self.repo, 'cat-file', '-e', self.upstream], capture_output=True
        )
        self.assertNotEqual(missing.returncode, 0)

    def test_the_only_git_commands_it_runs_in_the_folder_are_two_that_read(self):
        self.work_in_progress()
        ran, real = [], subprocess.run

        def spy(cmd, *args, **kwargs):
            if cmd and cmd[0] == 'git':
                ran.append([a for a in cmd[3:] if not a.startswith('--')][0])
            return real(cmd, *args, **kwargs)

        with mock.patch.object(scan.subprocess, 'run', side_effect=spy):
            self.assertTrue(self.scan()['ok'])
        self.assertEqual(ran, ['rev-parse', 'status'])

    def test_uncommitted_work_is_recorded_as_a_dirty_revision(self):
        self.work_in_progress()
        head = _git(self.repo, 'rev-parse', 'HEAD')
        self.assertEqual(self.scan()['head_commit'], f'{head}-dirty')

    def test_a_clean_folder_is_recorded_as_the_commit_it_is_on(self):
        _git(self.repo, 'checkout', '-q', '-b', 'feature/clean')
        head = _git(self.repo, 'rev-parse', 'HEAD')
        self.assertEqual(self.scan()['head_commit'], head)
        self.assertEqual(_git(self.repo, 'symbolic-ref', '--short', 'HEAD'), 'feature/clean')

    def test_the_auditor_runs_in_the_folder_with_read_tools_and_none_of_its_hooks(self):
        self.work_in_progress()
        self.assertIn('## tests', self.scan()['system_md'])
        argv = self.started_with()
        self.assertEqual(argv[argv.index('--tools') + 1], 'Read,Grep,Glob')
        # A subscription token: `--safe-mode` drops the repo's hooks, MCP servers and
        # plugins and keeps the sign-in (`--bare` would drop the sign-in too).
        self.assertIn('--safe-mode', argv)
        with open(self.cwd) as f:
            self.assertEqual(f.read().strip(), self.repo)


class ScanningACloneTheRunnerOwns(_Folder):
    """VARIC_LOCAL_REPO off: the clone is the runner's, and it is brought to the default
    branch's newest commit exactly as before."""

    def test_it_is_moved_to_the_default_branch_head(self):
        _git(self.repo, 'checkout', '-q', '-b', 'feature/wip')
        self.assertEqual(main.LOCAL_REPO, '')
        body = self.scan()
        self.assertTrue(body['ok'], body)
        self.assertEqual(_git(self.repo, 'symbolic-ref', '--short', 'HEAD'), 'main')
        self.assertEqual(_git(self.repo, 'rev-parse', 'HEAD'), self.upstream)
        self.assertEqual(body['head_commit'], self.upstream)
        self.assertNotIn('--safe-mode', self.started_with())
        self.assertNotIn('--bare', self.started_with())


if __name__ == '__main__':
    unittest.main()
