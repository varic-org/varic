"""FB-3 (per-stream target branch) — runner-side Sync guard.

The chokepoint (backend / orchestrator) sends the stream's resolved TARGET branch to the runner
as `default_branch`; the runner threads it straight through Sync (`_resolve_default_target`) and
Ship (`_git_ship_branch`) unchanged. The one runner-side addition is a Sync guard: a non-default
target X can be deleted or never pushed, so Sync must fail LOUD instead of silently rebasing onto
a missing ref. This test drives that guard through `_run_merge_op_cell`.

(The ship-side data-integrity guards — refuse the ff when the target is checked out / the tree is
dirty — already exist in `_git_ship_branch` and now cover a non-default target for free; they are
exercised in test_streams_merge.py.)
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from runner import main as rm


def _git(d, *a):
    return subprocess.run(['git', '-C', d, *a], capture_output=True, text=True)


class SyncTargetGuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='fb3-sync-')
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.repo = os.path.join(self.tmp, 'repo')
        os.makedirs(self.repo)
        _git(self.repo, 'init', '-q', '-b', 'main')
        _git(self.repo, 'config', 'user.email', 's@l')
        _git(self.repo, 'config', 'user.name', 's')
        with open(os.path.join(self.repo, 'f.txt'), 'w') as f:
            f.write('hi')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-q', '-m', 'init')
        _git(self.repo, 'branch', 'runner/stream-1')  # the stream's work branch exists

    def _run_sync(self, default_branch):
        """Drive one 'sync' merge-op offline; return the result dict posted back."""
        captured = {}

        def fake_post(base_url, headers, stream_id, op, result):
            captured['result'] = result

        with (
            mock.patch.object(rm, 'LOCAL_REPO', self.repo),
            mock.patch.object(rm, '_post_merge_op_result', fake_post),
            mock.patch.object(rm, '_fetch_credentials', lambda *a, **k: {}),
            mock.patch.object(rm, 'apply_claude_auth', lambda *a, **k: None),
            mock.patch.object(rm, '_managed_worktree_dir', lambda: self.tmp),
        ):
            rm._run_merge_op_cell(
                {
                    'stream_id': 1,
                    'op': 'sync',
                    'base_branch': 'runner/stream-1',
                    'default_branch': default_branch,
                },
                'tok',
                'http://x',
                {},
            )
        return captured.get('result')

    def test_sync_fails_loud_when_target_absent(self):
        # A target branch that does not exist in the clone must fail LOUD, not rebase onto nothing.
        result = self._run_sync('epic/does-not-exist')
        self.assertIsNotNone(result)
        self.assertEqual(result['outcome'], 'failed')
        self.assertIn('not found', result['note'])
        self.assertIn('epic/does-not-exist', result['note'])
        # the guard returns BEFORE creating a worktree — none was left behind
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'merge-1')))

    def test_sync_passes_guard_when_target_exists(self):
        # An existing target passes the guard (the stream branch == main here, so the rebase is a
        # clean no-op) — the outcome is never the 'not found' failure.
        with mock.patch.object(rm, '_build_test_gate', lambda *a, **k: (True, '')):
            result = self._run_sync('main')
        self.assertIsNotNone(result)
        self.assertNotIn('not found', (result.get('note') or ''))


class CloudShipPushTest(unittest.TestCase):
    """FB-3 cloud ship: `_git_ship_branch` must FF-PUSH the stream tip to origin/<target> and only
    report 'shipped' when origin actually advanced. Uses a bare repo as a fake `origin` and stubs
    the HTTPS remote to that path (the askpass/token plumbing is a no-op against a local bare repo).
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='fb3-cloudship-')
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        # Bare repo = the fake origin.
        self.origin = os.path.join(self.tmp, 'origin.git')
        _git(self.tmp, 'init', '-q', '--bare', '-b', 'main', self.origin)
        # Clone it (the runner's throwaway cloud clone).
        self.clone = os.path.join(self.tmp, 'clone')
        subprocess.run(
            ['git', 'clone', '-q', self.origin, self.clone], capture_output=True, text=True
        )
        _git(self.clone, 'config', 'user.email', 's@l')
        _git(self.clone, 'config', 'user.name', 's')
        # Seed main + the target branch epic/x, push both to origin.
        with open(os.path.join(self.clone, 'f.txt'), 'w') as f:
            f.write('base')
        _git(self.clone, 'add', '-A')
        _git(self.clone, 'commit', '-q', '-m', 'base')
        _git(self.clone, 'branch', 'epic/x')
        _git(self.clone, 'push', '-q', 'origin', 'main', 'epic/x')
        # The stream branch sits ON TOP of epic/x (a clean ff of the target).
        _git(self.clone, 'checkout', '-q', '-b', 'runner/stream-1', 'epic/x')
        with open(os.path.join(self.clone, 'f.txt'), 'w') as f:
            f.write('work')
        _git(self.clone, 'add', '-A')
        _git(self.clone, 'commit', '-q', '-m', 'stream work')
        self.stream_tip = _git(self.clone, 'rev-parse', 'runner/stream-1').stdout.strip()

    def _origin_ref(self, ref):
        return _git(self.origin, 'rev-parse', '--verify', '--quiet', ref).stdout.strip()

    def test_ff_push_advances_origin(self):
        result = _run_cloud_ship(self.clone, 'runner/stream-1', 'epic/x', self.origin)
        self.assertEqual(result['outcome'], 'shipped', result)
        self.assertEqual(self._origin_ref('epic/x'), self.stream_tip)
        self.assertEqual(result['last_main_sha'], self.stream_tip)

    def test_non_ff_refused_origin_unchanged(self):
        # Advance origin/epic/x underneath us (someone else pushed), so the stream is no longer a ff.
        other = os.path.join(self.tmp, 'other')
        subprocess.run(
            ['git', 'clone', '-q', '-b', 'epic/x', self.origin, other],
            capture_output=True,
            text=True,
        )
        _git(other, 'config', 'user.email', 'o@l')
        _git(other, 'config', 'user.name', 'o')
        with open(os.path.join(other, 'g.txt'), 'w') as f:
            f.write('divergent')
        _git(other, 'add', '-A')
        _git(other, 'commit', '-q', '-m', 'divergent')
        _git(other, 'push', '-q', 'origin', 'epic/x')
        moved_tip = self._origin_ref('epic/x')
        result = _run_cloud_ship(self.clone, 'runner/stream-1', 'epic/x', self.origin)
        self.assertEqual(result['outcome'], 'failed', result)
        self.assertIn('has moved', result['note'])
        self.assertEqual(self._origin_ref('epic/x'), moved_tip)  # origin untouched

    def test_no_creds_fails_loud(self):
        result = rm._git_ship_branch(self.clone, 'runner/stream-1', 'epic/x', creds={})
        self.assertEqual(result['outcome'], 'failed')
        self.assertIn('no GitHub credentials', result['note'])

    def test_cloud_default_branch_ship_pushes_origin(self):
        # SEV1 regression: cloud ship to the DEFAULT branch (target == the clone's CURRENT HEAD).
        # The persistent cloud clone has `main` checked out; before the fix this matched the local
        # `head == default_branch` ff-merge path and reported 'shipped' WITHOUT pushing — origin
        # never moved (silent work loss). The cloud short-circuit must push to origin/main instead.
        _git(self.clone, 'checkout', '-q', 'main')  # HEAD == the ship target
        self.assertEqual(_git(self.clone, 'symbolic-ref', '--short', 'HEAD').stdout.strip(), 'main')
        origin_main_before = self._origin_ref('main')
        result = _run_cloud_ship(self.clone, 'runner/stream-1', 'main', self.origin)
        # (a) actually PUSHED — bare origin/main advanced to the stream tip …
        self.assertEqual(result['outcome'], 'shipped', result)
        self.assertEqual(self._origin_ref('main'), self.stream_tip)
        self.assertNotEqual(self._origin_ref('main'), origin_main_before)
        self.assertEqual(result['last_main_sha'], self.stream_tip)
        # (b) … and did NOT merely ff the local clone while leaving origin behind (the SEV1 shape:
        # local main == stream tip but origin/main stale). Here origin IS the stream tip, so pass.


def _run_cloud_ship(clone, stream_branch, target, origin_path):
    """Drive `_git_ship_branch`'s cloud path against a LOCAL bare repo standing in for origin.
    The clone's `origin` remote already points at the bare repo, and `_cloud_ship_push` pushes to
    the https url built from `_repo_path(github_repo)`. We patch `_repo_path` to yield the bare
    path and strip the 'https://github.com/' + '.git' wrapper by rewriting the url in place via a
    git config insteadOf so the real git push lands on the bare repo."""
    # Route https://github.com/<origin_path>.git → the bare repo on disk.
    fake_url = f'https://github.com/{origin_path}.git'
    _git(clone, 'config', f'url.{origin_path}.insteadOf', fake_url)
    with (
        mock.patch.object(rm, 'LOCAL_REPO', ''),
        mock.patch.object(rm, '_repo_path', lambda repo: origin_path),
    ):
        return rm._git_ship_branch(
            clone, stream_branch, target, creds={'github_token': 'x', 'github_repo': origin_path}
        )


if __name__ == '__main__':
    unittest.main()
