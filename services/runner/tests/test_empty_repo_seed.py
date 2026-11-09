"""Empty-repo (zero-commit) seed guard — deterministic tests (real git, no mocks of git).

These prove `_ensure_repo_has_commit` (EMPTY_REPO_PLAN Phase 1): a genuinely
zero-commit repo (unborn HEAD AND no commits on any local or remote ref) gets exactly
ONE plumbing-built seed commit — the canonical empty tree via
hash-object/commit-tree/update-ref, so hooks never run and the index is never read —
landing on the CONFIGURED default branch; a repo with local commits anywhere
(including the `git checkout --orphan` unborn-HEAD shape) is byte-identically
untouched; a fetched empty-repo clone whose origin has commits is neither seeded nor
misdiagnosed (worktree setup branches off the remote ref via `_unborn_head_fallback`);
and a repo with NO git identity in scope still seeds via the inline `-c` fallback.

Every test runs under a hermetic git env (setUp): /dev/null global+system config,
scrubbed HOME/XDG_CONFIG_HOME, dropped GIT_AUTHOR_*/GIT_COMMITTER_*/EMAIL — so a
developer machine's hostile hooksPath/identity/signing config can't flip outcomes.

The helper runs `_git` from the PROCESS CWD (no -C), matching its production call
site in `_run_cell`, so each test chdirs into its tmpdir repo.
"""

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from runner.main import _current_branch, _ensure_repo_has_commit, _unborn_head_fallback

EMPTY_TREE = '4b825dc642cb6eb9a060e54bf8d69288fbee4904'


def _git_any(d, *a):
    return subprocess.run(['git', '-C', d, *a], capture_output=True, text=True)


def _git(d, *a):
    res = _git_any(d, *a)
    if res.returncode != 0:
        raise AssertionError(f'git {a} failed in {d}: {res.stderr.strip()}')
    return res


class TestEnsureRepoHasCommit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        out = subprocess.run(['git', 'version'], capture_output=True, text=True).stdout
        m = re.search(r'(\d+)\.(\d+)', out)
        if m and (int(m.group(1)), int(m.group(2))) < (2, 32):
            raise unittest.SkipTest(
                f'git >= 2.32 required (GIT_CONFIG_GLOBAL isolation floor); found {out.strip()}'
            )

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='empty-repo-')
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.addCleanup(os.chdir, os.getcwd())
        # Hermetic git env for EVERY test (fixtures included): no global/system config,
        # no author/committer env — a machine's hooksPath or exported GIT_AUTHOR_EMAIL
        # must not change what the helper (or a fixture commit) does.
        fake_home = os.path.join(self.tmp, 'home')
        os.makedirs(fake_home)
        drop = (
            'GIT_AUTHOR_EMAIL',
            'GIT_AUTHOR_NAME',
            'GIT_COMMITTER_EMAIL',
            'GIT_COMMITTER_NAME',
            'EMAIL',
        )
        clean = {k: v for k, v in os.environ.items() if k not in drop}
        clean.update(
            {
                'HOME': fake_home,
                'XDG_CONFIG_HOME': fake_home,
                'GIT_CONFIG_GLOBAL': '/dev/null',
                'GIT_CONFIG_SYSTEM': '/dev/null',
            }
        )
        patcher = mock.patch.dict(os.environ, clean, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _repo(self, name, identity=True):
        d = os.path.join(self.tmp, name)
        os.makedirs(d)
        _git(d, 'init', '-q', '-b', 'main')
        if identity:
            _git(d, 'config', 'user.email', 'user@example.com')
            _git(d, 'config', 'user.name', 'Real User')
        return d

    def test_ensure_commit_on_empty_repo(self):
        d = self._repo('empty')
        os.chdir(d)
        self.assertIsNone(_ensure_repo_has_commit('main'))
        self.assertEqual(
            _git_any(d, 'rev-parse', '--verify', 'HEAD').returncode,
            0,
            'seed must make HEAD resolve on a zero-commit repo',
        )
        # authored as the repo's configured user, NOT the runner fallback
        self.assertIn('user@example.com', _git(d, 'log', '-1', '--format=%ae').stdout)
        self.assertIsNone(_ensure_repo_has_commit('main'))  # idempotent: no second commit
        self.assertEqual(_git(d, 'rev-list', '--count', 'HEAD').stdout.strip(), '1')
        # the actual production failure mode being fixed
        wt = os.path.join(self.tmp, 'empty-wt')
        res = _git_any(d, 'worktree', 'add', '-b', 'seeded-branch', wt, 'HEAD')
        self.assertEqual(
            res.returncode, 0, f'worktree add off HEAD must succeed after the seed: {res.stderr}'
        )

    def test_ensure_commit_is_noop_when_commits_exist(self):
        d = self._repo('haslog')
        os.chdir(d)
        with open('a.txt', 'w') as f:
            f.write('A0\n')
        _git(d, 'add', '-A')
        _git(d, 'commit', '-qm', 'v0')
        head_before = _git(d, 'rev-parse', 'HEAD').stdout.strip()
        self.assertIsNone(_ensure_repo_has_commit('main'))
        self.assertEqual(
            _git(d, 'rev-list', '--count', 'HEAD').stdout.strip(),
            '1',
            'a repo with commits must be untouched (regression bar)',
        )
        self.assertEqual(_git(d, 'rev-parse', 'HEAD').stdout.strip(), head_before)

    def test_ensure_commit_without_git_identity(self):
        # The load-bearing identity test: no user.email/user.name anywhere in scope
        # (the hermetic setUp env guarantees nothing leaks in from global config or
        # author env vars) — the -c fallback must still land the seed.
        d = self._repo('noident', identity=False)
        os.chdir(d)
        self.assertIsNone(_ensure_repo_has_commit('main'))
        self.assertEqual(
            _git_any(d, 'rev-parse', '--verify', 'HEAD').returncode,
            0,
            'the seed must land via the -c fallback, never silently no-op',
        )
        self.assertEqual(_git(d, 'log', '-1', '--format=%ae').stdout.strip(), 'runner@varic.ai')

    def test_orphan_branch_with_history_is_untouched(self):
        # F1 regression: `git checkout --orphan` (gh-pages workflow) leaves HEAD unborn
        # in a repo FULL of commits, with the old tree staged. Seeding there would
        # commit the user's staged work onto their new branch. Must be a hard no-op.
        d = self._repo('orphan')
        os.chdir(d)
        with open('code.py', 'w') as f:
            f.write('print(1)\n')
        _git(d, 'add', '-A')
        _git(d, 'commit', '-qm', 'real work')
        _git(d, 'checkout', '-q', '--orphan', 'gh-pages')
        staged_before = _git(d, 'diff', '--cached', '--name-only').stdout
        diag = _ensure_repo_has_commit('main')
        self.assertIsNotNone(diag, 'the refusal must carry a diagnostic for the fail_log')
        self.assertIn('not seeding', diag)
        self.assertEqual(
            _git(d, 'rev-list', '--count', '--all').stdout.strip(),
            '1',
            'must not seed when commits exist on other refs',
        )
        self.assertNotEqual(
            _git_any(d, 'rev-parse', '--verify', 'gh-pages').returncode,
            0,
            'gh-pages must still be unborn — no commit created on it',
        )
        self.assertEqual(
            _git(d, 'diff', '--cached', '--name-only').stdout,
            staged_before,
            'staged index must be untouched',
        )

    def test_seed_never_captures_staged_files(self):
        # F2 regression: `git init` + `git add .env` (no .gitignore yet — the exact
        # first-evaluator state). Plumbing never reads the index, so the seed is the
        # canonical empty tree by construction — never the staged secret.
        d = self._repo('staged')
        os.chdir(d)
        with open('.env', 'w') as f:
            f.write('DB_PASSWORD=hunter2\n')
        _git(d, 'add', '-A')
        self.assertIsNone(_ensure_repo_has_commit('main'))
        self.assertEqual(_git_any(d, 'rev-parse', '--verify', 'HEAD').returncode, 0)
        self.assertEqual(
            _git(d, 'rev-parse', 'HEAD^{tree}').stdout.strip(),
            EMPTY_TREE,
            'seed must be the canonical empty tree — staged files must never be captured',
        )
        self.assertIn(
            '.env',
            _git(d, 'diff', '--cached', '--name-only').stdout,
            "the user's real index must keep .env staged",
        )

    def test_seed_ignores_hostile_hooks(self):
        # R1 regression: a global core.hooksPath pre-commit running `git add -A` used
        # to smuggle the un-ignored .env into the seed via the scratch index. Plumbing
        # runs NO hooks: tree stays empty and the hook must never execute.
        d = self._repo('hooked')
        hooks = os.path.join(self.tmp, 'hooks')
        os.makedirs(hooks)
        marker = os.path.join(self.tmp, 'hook-ran')
        hook = os.path.join(hooks, 'pre-commit')
        with open(hook, 'w') as f:
            f.write('#!/bin/sh\ntouch ' + marker + '\ngit add -A\n')
        os.chmod(hook, 0o755)
        gcfg = os.path.join(self.tmp, 'hostile-gitconfig')
        with open(gcfg, 'w') as f:
            f.write('[core]\n\thooksPath = ' + hooks + '\n')
        os.chdir(d)
        with open('.env', 'w') as f:
            f.write('DB_PASSWORD=hunter2\n')
        with mock.patch.dict(os.environ, {'GIT_CONFIG_GLOBAL': gcfg}, clear=False):
            diag = _ensure_repo_has_commit('main')
        self.assertIsNone(diag)
        self.assertEqual(_git_any(d, 'rev-parse', '--verify', 'HEAD').returncode, 0)
        self.assertEqual(
            _git(d, 'ls-tree', 'HEAD').stdout.strip(),
            '',
            'seed must be an empty tree even under hostile hooks',
        )
        self.assertFalse(os.path.exists(marker), 'plumbing must never run hooks')

    def test_seed_lands_on_configured_default_branch(self):
        # R2 regression: stock `git init` (no -b) leaves the unborn branch on master
        # (git 2.34 default — the runner box); seeding there makes stream Ship / PR
        # --base target a branch that doesn't exist. The seed must land on the
        # CONFIGURED default. The unborn branch is forced to master explicitly so the
        # retarget is exercised even on gits whose compiled default is already main.
        d = os.path.join(self.tmp, 'stockinit')
        os.makedirs(d)
        _git(d, 'init', '-q')  # deliberately NO -b
        _git(d, 'symbolic-ref', 'HEAD', 'refs/heads/master')  # the git-2.34 shape
        _git(d, 'config', 'user.email', 'user@example.com')
        _git(d, 'config', 'user.name', 'Real User')
        os.chdir(d)
        self.assertIsNone(_ensure_repo_has_commit('main'))
        self.assertEqual(
            _git_any(d, 'rev-parse', '--verify', 'refs/heads/main').returncode,
            0,
            'seed must land on the configured default branch',
        )
        self.assertEqual(_git(d, 'symbolic-ref', 'HEAD').stdout.strip(), 'refs/heads/main')
        self.assertNotEqual(
            _git_any(d, 'rev-parse', '--verify', 'refs/heads/master').returncode,
            0,
            'the stock unborn master must never be born',
        )

    def test_unborn_head_with_remote_refs_uses_remote_base(self):
        # R3 regression: clone of an empty GitHub repo, README added on origin, editor
        # autofetched: HEAD unborn but refs/remotes/origin/main has commits. Must NOT
        # seed (unrelated history would wedge future syncs), must NOT misdiagnose as an
        # orphan branch, and worktree setup must branch off the remote ref via
        # _unborn_head_fallback.
        origin = self._repo('r3-origin')
        with open(os.path.join(origin, 'README.md'), 'w') as f:
            f.write('# hi\n')
        _git(origin, 'add', '-A')
        _git(origin, 'commit', '-qm', 'init')
        d = self._repo('r3-local')
        _git(d, 'remote', 'add', 'origin', origin)
        _git(d, 'fetch', '-q', 'origin')
        os.chdir(d)
        diag = _ensure_repo_has_commit('main')
        self.assertIsNotNone(diag, 'remote-commits case must signal a diagnostic (no silent path)')
        self.assertNotIn(
            'orphan', diag, 'must not misdiagnose the fetched-empty-clone as an orphan branch'
        )
        self.assertNotEqual(
            _git_any(d, 'rev-parse', '--verify', 'HEAD').returncode,
            0,
            'must not seed when origin already has commits',
        )
        self.assertEqual(
            _unborn_head_fallback(['refs/remotes/origin/main']), 'refs/remotes/origin/main'
        )
        wt = os.path.join(self.tmp, 'r3-wt')
        res = _git_any(d, 'worktree', 'add', '-b', 'job-branch', wt, 'refs/remotes/origin/main')
        self.assertEqual(
            res.returncode, 0, f'worktree add off the remote ref must succeed: {res.stderr}'
        )

    def test_base_push_gate_never_authorizes_a_wip_branch(self):
        # R4-1 regression. The delivery fork (git push + gh) is not unit-testable
        # offline (needs a real remote + gh + creds), so this asserts the narrowest
        # testable layer: the base-push gate predicate as _run_cell computes it, driven
        # by the real _current_branch() value source over both branch states.
        #
        # Wedge: a repo WITH history whose checkout sits on a private, never-pushed WIP
        # branch. Pre-R4 that state failed loudly at `gh pr create`; the naive base-push
        # would instead publish the user's unpushed commits. The load-bearing gate is
        # `pr_base == cred_default_branch` where `pr_base = delivery_base or
        # original_branch` (R11, 04fd6b6) — true only for the from-scratch seeded case
        # (seed always lands on the default), never for a WIP branch or a user-picked
        # non-default base (assumed to already exist on the remote).
        def gate(
            original_branch, cred_default_branch, push_rc=0, delivery_mode='pr', delivery_base=''
        ):
            pr_base = delivery_base or original_branch
            return push_rc == 0 and delivery_mode != 'branch' and pr_base == cred_default_branch

        # Bind this mirrored predicate to the real one so it can't silently drift.
        # Read main.py AND its seam siblings: the gate itself moved to delivery.py when
        # _run_cell was broken up, and a test that names one file stops covering the
        # code the moment it moves — silently, since a missing string is indistinguishable
        # from a deleted gate here.
        here = os.path.dirname(os.path.dirname(__file__))
        main_src = '\n'.join(
            open(os.path.join(here, f)).read()
            for f in sorted(os.listdir(here))
            if f.endswith('.py') and not f.startswith('test_')
        )
        # Whitespace-STRIPPED on both sides. This pins the gate's LOGIC, not its layout:
        # `ruff format` is free to break the condition across lines (and did), which would
        # otherwise fail a test whose subject never changed.
        squash = lambda s: re.sub(r'\s+', '', s)  # noqa: E731
        self.assertIn(
            squash(
                "push.returncode == 0 and delivery_mode != 'branch' and pr_base == cred_default_branch"
            ),
            squash(main_src),
            'the base-push gate in _run_cell drifted from this test mirror',
        )
        self.assertIn(
            'pr_base = delivery_base or original_branch',
            main_src,
            "pr_base's definition drifted from this test mirror",
        )

        d = self._repo('wipgate')
        os.chdir(d)
        with open('code.py', 'w') as f:
            f.write('print(1)\n')
        _git(d, 'add', '-A')
        _git(d, 'commit', '-qm', 'real work')

        # (b) WIP branch on a repo with history -> gate must be False (no base-push).
        _git(d, 'checkout', '-q', '-b', 'wip-experiments')
        wip_branch = _current_branch()
        self.assertEqual(wip_branch, 'wip-experiments')
        self.assertFalse(
            gate(wip_branch, 'main'), "a user's private WIP branch must never authorize a base-push"
        )

        # (a) from-scratch seeded case (checkout on the default) -> gate passes.
        _git(d, 'checkout', '-q', 'main')
        default_branch = _current_branch()
        self.assertEqual(default_branch, 'main')
        self.assertTrue(
            gate(default_branch, 'main'), 'the seeded-default case must still push the base'
        )
        # And the other conditions still guard as before.
        self.assertFalse(gate(default_branch, 'main', delivery_mode='branch'))
        self.assertFalse(gate(default_branch, 'main', push_rc=1))
        # A user-picked non-default base never authorizes a base-push either.
        self.assertFalse(gate(default_branch, 'main', delivery_base='release/v2'))


if __name__ == '__main__':
    unittest.main()
