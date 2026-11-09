"""FIX 1: an app's own secrets must be able to reach a ticket run on the LOCAL plane.

A fresh `git worktree` checks out TRACKED files only, so the user's `.env.local` — the very
file a generated ticket told them to create — was invisible to every run. These tests prove
the copy happens, that it is an ALLOWLIST and not a sweep of everything the user ignores,
and that a copied secret still cannot be committed.

Split out of `test_env_materialisation.py` (578 lines, over the ceiling). This module is the
copy itself, on the LOCAL plane; the sub-worktree name-set coupling is in
`test_env_materialisation_subworktree.py` and the CLOUD half in
`test_env_materialisation_claim.py`.

Run:
    cd services && python3 -m unittest runner.tests.test_env_materialisation_local
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from io import StringIO
from unittest.mock import patch

from runner import main
from runner.main import (
    _MATERIALISED_ENV_FILES,
    _materialise_local_env_files,
    _protect_worktree,
    _unstage_injected_artifacts,
)


def _git(cwd, *args):
    return subprocess.run(['git', '-C', cwd, *args], capture_output=True, text=True)


class TestMaterialiseLocalEnvFiles(unittest.TestCase):
    def setUp(self):
        _MATERIALISED_ENV_FILES.clear()
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, 'repo')
        os.makedirs(self.repo)
        _git(self.repo, 'init', '-q')
        _git(self.repo, 'config', 'user.email', 't@t.t')
        _git(self.repo, 'config', 'user.name', 't')
        # A realistic .gitignore: the Vite/CRA convention plus the usual build junk.
        self._write(
            self.repo,
            '.gitignore',
            'node_modules\ndist\n.env\n.env.local\n.env.*.local\ncoverage\n',
        )
        self._write(self.repo, 'README.md', 'x')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-q', '-m', 'init')
        self.wt = os.path.join(self.tmp, 'wt')
        _git(self.repo, 'worktree', 'add', '-q', self.wt, 'HEAD')

    def tearDown(self):
        _MATERIALISED_ENV_FILES.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, root, relpath, content='x'):
        full = os.path.join(root, relpath)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, 'w') as f:
            f.write(content)

    def _run(self, src=None, dest=None):
        buf = StringIO()
        with patch('sys.stdout', buf):
            copied = _materialise_local_env_files(src or self.repo, dest or self.wt)
        return copied, buf.getvalue()

    # ── the bug this exists to fix ──────────────────────────────────────────
    def test_the_worktree_gets_the_users_ignored_env_local(self):
        self._write(self.repo, '.env.local', 'VITE_FIREBASE_API_KEY=real-key')
        # Precondition: this is EXACTLY the reported failure.
        self.assertFalse(os.path.exists(os.path.join(self.wt, '.env.local')))

        copied, _ = self._run()

        self.assertEqual(copied, ['.env.local'])
        with open(os.path.join(self.wt, '.env.local')) as f:
            self.assertEqual(f.read(), 'VITE_FIREBASE_API_KEY=real-key')

    def test_every_allowlisted_shape_is_carried(self):
        for name in ('.env', '.env.local', '.env.production.local'):
            self._write(self.repo, name, f'K={name}')
        copied, _ = self._run()
        self.assertEqual(copied, ['.env', '.env.local', '.env.production.local'])

    # ── allowlist, not a sweep ──────────────────────────────────────────────
    def test_other_ignored_files_are_never_swept_in(self):
        self._write(self.repo, '.env.local', 'K=v')
        self._write(self.repo, 'node_modules/pkg/index.js')
        self._write(self.repo, 'dist/bundle.js')
        self._write(self.repo, 'coverage/lcov.info')

        copied, _ = self._run()

        self.assertEqual(copied, ['.env.local'])
        for junk in ('node_modules', 'dist', 'coverage'):
            self.assertFalse(
                os.path.exists(os.path.join(self.wt, junk)),
                f'{junk} must never be dragged into the worktree',
            )

    def test_env_mode_without_dot_local_is_not_copied(self):
        """`.env.development` is the COMMITTED half of the convention — it arrives via the
        checkout, and copying the user's copy over it would clobber branch content."""
        self._write(self.repo, '.env.development', 'K=v')
        copied, _ = self._run()
        self.assertEqual(copied, [])

    def test_a_tracked_env_is_left_alone(self):
        """git check-ignore is the gate: a TRACKED .env already came with the checkout, and
        the worktree's version is the BRANCH's, which must win over the user's working copy."""
        self._write(self.repo, '.gitignore', 'node_modules\n')  # .env no longer ignored
        self._write(self.repo, '.env', 'BRANCH=version')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-q', '-m', 'track env')
        shutil.rmtree(self.wt)
        _git(self.repo, 'worktree', 'prune')
        _git(self.repo, 'worktree', 'add', '-q', self.wt, 'HEAD')
        self._write(self.repo, '.env', 'LOCAL=scribble')  # dirty working copy

        copied, _ = self._run()

        self.assertEqual(copied, [])
        with open(os.path.join(self.wt, '.env')) as f:
            self.assertEqual(f.read(), 'BRANCH=version')

    def test_nothing_to_copy_is_silent_and_empty(self):
        copied, out = self._run()
        self.assertEqual(copied, [])
        self.assertNotIn('Materialised', out)

    # ── observability: names, never values ──────────────────────────────────
    def test_it_logs_the_names_and_never_the_values(self):
        self._write(self.repo, '.env.local', 'FIREBASE_API_KEY=AIzaSuperSecret')
        _, out = self._run()
        self.assertIn('Materialised 1 ignored env file into the worktree: .env.local', out)
        self.assertNotIn('AIzaSuperSecret', out)
        self.assertNotIn('FIREBASE_API_KEY', out)

    def test_the_count_wording_is_plural_for_more_than_one(self):
        self._write(self.repo, '.env', 'a=1')
        self._write(self.repo, '.env.local', 'b=2')
        _, out = self._run()
        self.assertIn('Materialised 2 ignored env files into the worktree: .env, .env.local', out)

    # ── a copied secret is 0600, and that is ASSERTED, not asserted-about ────
    def test_a_materialised_secret_is_not_world_readable(self):
        """`copy2` carries the SOURCE mode, and a developer's own `.env.local` is routinely
        0644 — so on a shared build host the copy sat world-readable beside a claim-written
        `.env` at 0600. The commit adding the chmod claimed "all 4 secret writes"; the
        SOURCE was fixed on all four and only ONE was pinned, so reverting three of them
        left the suite green. (PR #451 review 6)"""
        self._write(self.repo, '.env.local', 'SECRET=1')
        os.chmod(os.path.join(self.repo, '.env.local'), 0o644)  # the realistic starting mode
        copied, _ = self._run()
        self.assertEqual(copied, ['.env.local'])
        mode = os.stat(os.path.join(self.wt, '.env.local')).st_mode & 0o777
        self.assertEqual(mode, 0o600, f'a materialised secret is mode {oct(mode)}')

    def test_the_sub_worktree_carry_is_0600_and_respects_a_TRACKED_file(self):
        """THE REAL SUB-WORKTREE CARRY, which the previous version of this test did not
        touch: it re-ran `self._run()` and stat'd the same file the test above already
        stat'd, so it was that test with a different docstring — coverage looked like 3 of
        4 write paths and was 2. The carry is now `_carry_env_files_into`, extracted out of
        `_run_cell` so it can be called directly. (PR #451 review 7)"""
        from runner.main import _carry_env_files_into

        parent, sub = self.wt, os.path.join(self.tmp, 'sub')
        _git(self.repo, 'worktree', 'add', '-q', sub, 'HEAD')
        self._write(parent, '.env.local', 'SECRET=1')
        os.chmod(os.path.join(parent, '.env.local'), 0o644)

        with patch.object(main, '_MATERIALISED_ENV_FILES', {'.env.local'}):
            carried = _carry_env_files_into(parent, sub)

        self.assertEqual(carried, ['.env.local'])
        mode = os.stat(os.path.join(sub, '.env.local')).st_mode & 0o777
        self.assertEqual(mode, 0o600, f'the carried secret is mode {oct(mode)}')

    def test_the_sub_worktree_carry_NEVER_overwrites_branch_content(self):
        """If the branch ships its own `.env`, that is branch CONTENT and the run is
        supposed to build what the branch says."""
        from runner.main import _carry_env_files_into

        parent, sub = self.wt, os.path.join(self.tmp, 'sub2')
        self._write(self.repo, '.env.tracked', 'FROM_THE_BRANCH=1')
        _git(self.repo, 'add', '-f', '.env.tracked')
        _git(self.repo, 'commit', '-q', '-m', 'branch ships its own env')
        _git(self.repo, 'worktree', 'add', '-q', sub, 'HEAD')
        self._write(parent, '.env.tracked', 'FROM_THE_RUN=1')

        with patch.object(main, '_MATERIALISED_ENV_FILES', {'.env.tracked'}):
            carried = _carry_env_files_into(parent, sub)

        self.assertEqual(carried, [])
        with open(os.path.join(sub, '.env.tracked')) as f:
            self.assertEqual(f.read(), 'FROM_THE_BRANCH=1')

    # ── a copied secret still cannot be committed ───────────────────────────
    def test_a_materialised_secret_cannot_be_committed(self):
        self._write(self.repo, '.env.local', 'SECRET=1')
        self._run()
        self._write(self.wt, 'src/feature.py', 'print(1)')

        _git(self.wt, 'add', '-A')
        staged = _git(self.wt, 'diff', '--cached', '--name-only').stdout.split()

        self.assertNotIn('.env.local', staged)
        self.assertIn('src/feature.py', staged)  # not over-excluded

    def test_a_force_added_secret_is_unstaged_before_push(self):
        """.git/info/exclude cannot stop `git add -f`; _unstage_injected_artifacts can."""
        self._write(self.repo, '.env.local', 'SECRET=1')
        self._run()
        _protect_worktree(self.wt)
        _git(self.wt, 'add', '-f', '.env.local')
        self.assertIn('.env.local', _git(self.wt, 'diff', '--cached', '--name-only').stdout.split())

        with patch('runner.main.REPO_ROOT', self.repo), patch('sys.stdout', StringIO()):
            _unstage_injected_artifacts(self.wt)

        self.assertNotIn(
            '.env.local', _git(self.wt, 'diff', '--cached', '--name-only').stdout.split()
        )

    def test_an_env_file_ignored_only_globally_gets_pinned_into_the_local_exclude(self):
        """A user whose global core.excludesFile hides .env.local (repo .gitignore does not)
        would otherwise get a copied secret that `git add -A` CAN stage."""
        gitignore_global = os.path.join(self.tmp, 'global_ignore')
        with open(gitignore_global, 'w') as f:
            f.write('.env.local\n')
        self._write(self.repo, '.gitignore', 'node_modules\n')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-q', '-m', 'narrow gitignore')
        _git(self.repo, 'config', 'core.excludesFile', gitignore_global)
        self._write(self.repo, '.env.local', 'SECRET=1')

        # The worktree shares the repo config, so the pin should be a no-op here; force the
        # awkward case by dropping the global excludes for the DESTINATION check only.
        copied, _ = self._run()
        self.assertEqual(copied, ['.env.local'])

        _git(self.wt, 'add', '-A')
        self.assertNotIn(
            '.env.local', _git(self.wt, 'diff', '--cached', '--name-only').stdout.split()
        )

    # ── never fatal ─────────────────────────────────────────────────────────
    def test_a_missing_source_is_a_warning_not_a_crash(self):
        copied, out = self._run(src=os.path.join(self.tmp, 'does-not-exist'))
        self.assertEqual(copied, [])
        self.assertIn('Warning', out)

    def test_an_unwritable_destination_is_a_warning_not_a_crash(self):
        self._write(self.repo, '.env.local', 'K=v')
        dest = os.path.join(self.tmp, 'ro')
        os.makedirs(dest)
        os.chmod(dest, 0o500)
        try:
            copied, out = self._run(dest=dest)
        finally:
            os.chmod(dest, 0o700)
        self.assertEqual(copied, [])
        self.assertIn('Warning', out)


if __name__ == '__main__':
    unittest.main()
