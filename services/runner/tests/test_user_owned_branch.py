"""FB-27/FB-30 — a stream may work on a branch the USER owns.

These run against real git in a tmpdir, because every guard here is a claim about what git
actually does to a ref. The load-bearing assertion is the NEGATIVE one in
`test_attach_does_not_move_the_users_branch`: the shipped code path ran
`git worktree add -B <branch> <base>`, and `-B` RESETS the branch to the base point. Pointed at a
user's branch that would rewind it to the fork base and orphan the very commits the stream was
asked to build on. A test that only checked "a worktree appeared" passes on that bug.

`python3 -m unittest runner.tests.test_user_owned_branch`
"""

import os
import shutil
import subprocess
import tempfile
import unittest

from runner import main as rm


def _git(d, *a):
    return subprocess.run(['git', '-C', d, *a], capture_output=True, text=True)


def _init_repo(path, default_branch='main'):
    os.makedirs(path, exist_ok=True)
    _git(path, 'init', '-q', '-b', default_branch)
    _git(path, 'config', 'user.email', 't@t.t')
    _git(path, 'config', 'user.name', 'T')
    with open(os.path.join(path, 'README.md'), 'w') as fh:
        fh.write('base\n')
    _git(path, 'add', '-A')
    _git(path, 'commit', '-q', '-m', 'base')
    return _git(path, 'rev-parse', 'HEAD').stdout.strip()


class AttachWorktreeTest(unittest.TestCase):
    """The worktree shapes, asserted on the REF, not on the worktree."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='fb27-attach-')
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.repo = os.path.join(self.tmp, 'repo')
        self.main_sha = _init_repo(self.repo)
        # The user's branch, with a commit of their own that main does not have.
        _git(self.repo, 'checkout', '-q', '-b', 'feat/mine')
        with open(os.path.join(self.repo, 'mine.txt'), 'w') as fh:
            fh.write('my work\n')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-q', '-m', 'my work')
        self.mine_sha = _git(self.repo, 'rev-parse', 'feat/mine').stdout.strip()
        _git(self.repo, 'checkout', '-q', 'main')
        self.assertNotEqual(self.mine_sha, self.main_sha)

    def test_attach_does_not_move_the_users_branch(self):
        """THE regression guard: attaching must leave refs/heads/<branch> exactly where it was.

        This is what `-B` broke. Asserting on the tip SHA (not on the worktree's existence) is
        the only form of this test that fails against the destructive version.
        """
        wt = os.path.join(self.tmp, 'wt')
        add = _git(self.repo, 'worktree', 'add', wt, 'feat/mine')
        self.assertEqual(add.returncode, 0, add.stderr)
        self.assertEqual(_git(self.repo, 'rev-parse', 'feat/mine').stdout.strip(), self.mine_sha)
        self.assertTrue(
            os.path.exists(os.path.join(wt, 'mine.txt')),
            "the attached worktree must contain the user's commit",
        )

    def test_dash_capital_b_would_have_rewound_it(self):
        """Pin the hazard itself, so nobody 'simplifies' the attach path back to `-B`."""
        wt = os.path.join(self.tmp, 'wt-b')
        add = _git(self.repo, 'worktree', 'add', '-B', 'feat/mine', wt, 'main')
        self.assertEqual(add.returncode, 0, add.stderr)
        self.assertEqual(
            _git(self.repo, 'rev-parse', 'feat/mine').stdout.strip(),
            self.main_sha,
            '-B resets the branch to the base point — this is the data loss',
        )
        self.assertFalse(os.path.exists(os.path.join(wt, 'mine.txt')))

    def test_checked_out_branch_is_detected(self):
        """The refusal predicate. git blocks a second checkout anyway; we want to say so first."""
        _git(self.repo, 'checkout', '-q', 'feat/mine')
        self.assertTrue(rm._branch_checked_out(self.repo, 'feat/mine'))
        self.assertFalse(rm._branch_checked_out(self.repo, 'main'))


class AttachHelperTest(unittest.TestCase):
    """`_attach_user_branch_worktree` — the extracted attach path, against real git + a real
    bare origin. This is the function that decides what happens to a ref we do not own."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='fb27-helper-')
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.origin = os.path.join(self.tmp, 'origin.git')
        subprocess.run(
            ['git', 'init', '-q', '--bare', '-b', 'main', self.origin],
            capture_output=True,
            text=True,
        )
        self.repo = os.path.join(self.tmp, 'clone')
        _init_repo(self.repo)
        _git(self.repo, 'remote', 'add', 'origin', self.origin)
        _git(self.repo, 'push', '-q', 'origin', 'main')
        # The user's branch, pushed to origin.
        _git(self.repo, 'checkout', '-q', '-b', 'feat/mine')
        with open(os.path.join(self.repo, 'mine.txt'), 'w') as fh:
            fh.write('v1\n')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-q', '-m', 'mine v1')
        _git(self.repo, 'push', '-q', 'origin', 'feat/mine')
        self.v1 = _git(self.repo, 'rev-parse', 'feat/mine').stdout.strip()
        _git(self.repo, 'checkout', '-q', 'main')

    def _push_from_elsewhere(self):
        """Simulate the USER pushing to their own branch between two runs."""
        other = os.path.join(self.tmp, 'other')
        subprocess.run(['git', 'clone', '-q', self.origin, other], capture_output=True, text=True)
        _git(other, 'config', 'user.email', 't@t.t')
        _git(other, 'config', 'user.name', 'T')
        _git(other, 'checkout', '-q', 'feat/mine')
        with open(os.path.join(other, 'mine.txt'), 'w') as fh:
            fh.write('v2\n')
        _git(other, 'add', '-A')
        _git(other, 'commit', '-q', '-m', 'mine v2')
        _git(other, 'push', '-q', 'origin', 'feat/mine')
        return _git(other, 'rev-parse', 'feat/mine').stdout.strip()

    def test_cloud_run_picks_up_a_push_made_between_runs(self):
        """THE bug this fix closes. The cloud clone is persistent and only refreshes the default
        branch, so run 2 would otherwise attach to run 1's stale tip and build on old code."""
        v2 = self._push_from_elsewhere()
        self.assertEqual(
            _git(self.repo, 'rev-parse', 'feat/mine').stdout.strip(),
            self.v1,
            'precondition: the local ref is stale',
        )
        wt = os.path.join(self.tmp, 'wt')
        res, refusal = rm._attach_user_branch_worktree('feat/mine', wt, False, cwd=self.repo)
        self.assertIsNone(refusal)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(
            _git(self.repo, 'rev-parse', 'feat/mine').stdout.strip(),
            v2,
            'the local ref must be fast-forwarded to what the user pushed',
        )
        with open(os.path.join(wt, 'mine.txt')) as fh:
            self.assertEqual(fh.read().strip(), 'v2')

    def test_a_diverged_local_ref_is_never_rewound(self):
        """If the local ref has commits origin lacks, the fast-forward must FAIL and leave it
        alone — losing a commit is worse than building on a stale base."""
        # Local gains a commit that origin does not have...
        _git(self.repo, 'checkout', '-q', 'feat/mine')
        with open(os.path.join(self.repo, 'local-only.txt'), 'w') as fh:
            fh.write('x\n')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-q', '-m', 'local only')
        local_tip = _git(self.repo, 'rev-parse', 'feat/mine').stdout.strip()
        _git(self.repo, 'checkout', '-q', 'main')
        # ...and origin moves too, so the histories diverge.
        self._push_from_elsewhere()
        wt = os.path.join(self.tmp, 'wt2')
        res, refusal = rm._attach_user_branch_worktree('feat/mine', wt, False, cwd=self.repo)
        self.assertIsNone(refusal, 'a non-ff refresh is non-fatal — Ship catches real divergence')
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(
            _git(self.repo, 'rev-parse', 'feat/mine').stdout.strip(),
            local_tip,
            'the local ref must be untouched, never reset to origin',
        )

    def test_local_mode_never_touches_origin(self):
        v1 = self.v1
        wt = os.path.join(self.tmp, 'wt3')
        res, refusal = rm._attach_user_branch_worktree('feat/mine', wt, True, cwd=self.repo)
        self.assertIsNone(refusal)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(_git(self.repo, 'rev-parse', 'feat/mine').stdout.strip(), v1)

    def test_checked_out_branch_is_refused_with_a_reason(self):
        _git(self.repo, 'checkout', '-q', 'feat/mine')
        res, refusal = rm._attach_user_branch_worktree(
            'feat/mine', os.path.join(self.tmp, 'wt4'), True, cwd=self.repo
        )
        self.assertIsNotNone(refusal)
        self.assertIn('feat/mine', refusal)
        self.assertIn('checked out', refusal)
        self.assertNotEqual(res.returncode, 0)

    def test_a_vanished_branch_is_refused_not_invented(self):
        res, refusal = rm._attach_user_branch_worktree(
            'feat/gone', os.path.join(self.tmp, 'wt5'), True, cwd=self.repo
        )
        self.assertIsNotNone(refusal)
        self.assertIn('no longer exists', refusal)
        self.assertNotEqual(res.returncode, 0)
        # And nothing was created in its place.
        self.assertNotEqual(_git(self.repo, 'rev-parse', '--verify', 'feat/gone').returncode, 0)

    def test_a_branch_only_on_origin_is_created_at_the_remote_tip(self):
        v2 = self._push_from_elsewhere()
        _git(self.repo, 'branch', '-D', 'feat/mine')
        wt = os.path.join(self.tmp, 'wt6')
        res, refusal = rm._attach_user_branch_worktree('feat/mine', wt, False, cwd=self.repo)
        self.assertIsNone(refusal)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(_git(self.repo, 'rev-parse', 'feat/mine').stdout.strip(), v2)


class SyncMergesInsteadOfRebasingTest(unittest.TestCase):
    """Sync on a user-owned branch must MERGE the target in, never rewrite the branch."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='fb27-sync-')
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.repo = os.path.join(self.tmp, 'repo')
        _init_repo(self.repo)
        _git(self.repo, 'checkout', '-q', '-b', 'feat/mine')
        with open(os.path.join(self.repo, 'mine.txt'), 'w') as fh:
            fh.write('my work\n')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-q', '-m', 'my work')
        self.mine_sha = _git(self.repo, 'rev-parse', 'HEAD').stdout.strip()
        # main moves ahead, touching a DIFFERENT file so the merge is clean.
        _git(self.repo, 'checkout', '-q', 'main')
        with open(os.path.join(self.repo, 'theirs.txt'), 'w') as fh:
            fh.write('their work\n')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-q', '-m', 'their work')
        _git(self.repo, 'checkout', '-q', 'feat/mine')

    def _resolver_must_not_run(self, *a, **kw):
        self.fail('the resolver must never be consulted on a user-owned branch')

    def test_merge_keeps_the_users_commit_reachable_by_sha(self):
        out = rm._git_sync_branch(
            self.repo, 'refs/heads/main', self._resolver_must_not_run, user_owned=True
        )
        self.assertEqual(out['outcome'], 'synced', out)
        # A rebase would have rewritten 'my work' into a NEW sha. A merge keeps the original
        # commit in history — that is the whole difference, so assert on ancestry.
        anc = _git(self.repo, 'merge-base', '--is-ancestor', self.mine_sha, 'HEAD')
        self.assertEqual(
            anc.returncode, 0, "the user's original commit must still be an ancestor after Sync"
        )
        self.assertTrue(os.path.exists(os.path.join(self.repo, 'theirs.txt')))

    def test_conflict_is_surfaced_not_auto_resolved(self):
        # Make the same file conflict on both sides.
        _git(self.repo, 'checkout', '-q', 'main')
        with open(os.path.join(self.repo, 'shared.txt'), 'w') as fh:
            fh.write('theirs\n')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-q', '-m', 'theirs shared')
        _git(self.repo, 'checkout', '-q', 'feat/mine')
        with open(os.path.join(self.repo, 'shared.txt'), 'w') as fh:
            fh.write('mine\n')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-q', '-m', 'mine shared')
        tip = _git(self.repo, 'rev-parse', 'HEAD').stdout.strip()

        out = rm._git_sync_branch(
            self.repo, 'refs/heads/main', self._resolver_must_not_run, user_owned=True
        )
        self.assertEqual(out['outcome'], 'conflict', out)
        self.assertIn('shared.txt', out['conflict_detail'])
        # Aborted cleanly: the branch is exactly where it was, and no merge is in progress.
        self.assertEqual(_git(self.repo, 'rev-parse', 'HEAD').stdout.strip(), tip)
        self.assertFalse(os.path.exists(os.path.join(self.repo, '.git', 'MERGE_HEAD')))


class ShipDeliversAPullRequestTest(unittest.TestCase):
    """Ship on a user-owned branch must never claim success without a PR to point at."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='fb27-ship-')
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.repo = os.path.join(self.tmp, 'repo')
        _init_repo(self.repo)

    def test_no_credentials_fails_loudly(self):
        out = rm._ship_pull_request(self.repo, 'feat/mine', 'main', {})
        self.assertEqual(out['outcome'], 'failed')
        self.assertIn('pull request', out['note'])

    def test_missing_github_repo_fails_loudly(self):
        out = rm._ship_pull_request(self.repo, 'feat/mine', 'main', {'github_token': 't'})
        self.assertEqual(out['outcome'], 'failed')


class CapabilityAdvertisementTest(unittest.TestCase):
    """The handshake exists because the runner ignores `contract_version` — if this runner stops
    advertising the capability, the control plane withholds attach-mode work and streams idle."""

    def test_user_branch_capability_is_advertised(self):
        self.assertIn('user-branch', rm.RUNNER_CAPS)
        self.assertEqual(rm.CAPS_PARAM['caps'], ','.join(rm.RUNNER_CAPS))

    def test_runner_still_ignores_contract_version(self):
        """Documents WHY the handshake is needed. If the runner ever starts enforcing the
        version, revisit whether the caps param is still the right mechanism."""
        with open(os.path.join(os.path.dirname(rm.__file__), 'main.py')) as fh:
            src = fh.read()
        self.assertNotIn(
            'contract_version',
            src,
            'the runner now reads contract_version — revisit the caps handshake',
        )


if __name__ == '__main__':
    unittest.main()
