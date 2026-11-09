"""Adversarial QA for the never-commit invariant of CODEBASE_RULEBOOK.md.

These tests try to BREAK the guarantee that the runner-injected rulebook never lands
in the customer's PR. They probe explicit adds, commit -a, sub-worktrees, pre-tracked
files, and _protect_worktree failure.
"""

import os
import subprocess
import tempfile
import unittest

from runner import main


def _git(cwd, *args, check=True):
    return subprocess.run(['git', '-C', cwd, *args], capture_output=True, text=True, check=check)


def _init_repo(d):
    _git(d, 'init')
    _git(d, 'config', 'user.email', 't@t.t')
    _git(d, 'config', 'user.name', 't')
    # an initial commit so HEAD exists (sub-worktrees need it)
    with open(os.path.join(d, 'seed.txt'), 'w') as f:
        f.write('seed\n')
    _git(d, 'add', 'seed.txt')
    _git(d, 'commit', '-m', 'seed')


class TestExplicitAddAttacks(unittest.TestCase):
    """git add -A is the happy path. Attack the explicit/forced variants."""

    def test_explicit_add_by_name_is_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            _init_repo(d)
            main._protect_worktree(d)
            with open(os.path.join(d, 'CODEBASE_RULEBOOK.md'), 'w') as f:
                f.write('# rb\n')
            # Worker explicitly names the file. Excludes do NOT stop an explicit add by path.
            r = _git(d, 'add', 'CODEBASE_RULEBOOK.md', check=False)
            staged = _git(d, 'diff', '--cached', '--name-only').stdout.split()
            self.assertNotIn(
                'CODEBASE_RULEBOOK.md',
                staged,
                msg=f'explicit `git add CODEBASE_RULEBOOK.md` staged the file! add rc={r.returncode} '
                f'stderr={r.stderr!r}',
            )

    def test_forced_add_is_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            _init_repo(d)
            main._protect_worktree(d)
            with open(os.path.join(d, 'CODEBASE_RULEBOOK.md'), 'w') as f:
                f.write('# rb\n')
            # `git add -f` bypasses .git/info/exclude — the exclude cannot stop it.
            _git(d, 'add', '-f', 'CODEBASE_RULEBOOK.md', check=False)
            # The pre-push guard is the belt-and-suspenders that unstages it.
            main._unstage_injected_artifacts(d)
            staged = _git(d, 'diff', '--cached', '--name-only').stdout.split()
            self.assertNotIn(
                'CODEBASE_RULEBOOK.md',
                staged,
                msg='`git add -f` forced the excluded rulebook into the index!',
            )

    def test_commit_a_does_not_include_rulebook(self):
        """git commit -a stages tracked modifications. The rulebook is untracked+excluded,
        so -a should not pick it up. Verifies it never reaches a commit."""
        with tempfile.TemporaryDirectory() as d:
            _init_repo(d)
            main._protect_worktree(d)
            # modify a tracked file + inject rulebook
            with open(os.path.join(d, 'seed.txt'), 'w') as f:
                f.write('changed\n')
            with open(os.path.join(d, 'CODEBASE_RULEBOOK.md'), 'w') as f:
                f.write('# rb\n')
            _git(d, 'commit', '-am', 'work', check=False)
            files = _git(d, 'show', '--name-only', '--pretty=format:', 'HEAD').stdout.split()
            self.assertNotIn(
                'CODEBASE_RULEBOOK.md', files, msg='git commit -a committed the rulebook!'
            )


class TestSubWorktreeAttacks(unittest.TestCase):
    """Multi-ticket runs operate in SUB-worktrees (`git worktree add` from HEAD). They
    share the parent's common .git. Verify the rulebook can't leak via a sub-worktree."""

    def test_rulebook_not_present_in_subworktree(self):
        with tempfile.TemporaryDirectory() as d:
            _init_repo(d)
            main._protect_worktree(d)
            # parent worktree gets the injected file (as in _run_cell)
            with open(os.path.join(d, 'CODEBASE_RULEBOOK.md'), 'w') as f:
                f.write('# rb\n')
            sub = os.path.join(d, 'sub_wt')
            # mirrors runner: git worktree add -b <branch> <subdir> HEAD
            _git(d, 'worktree', 'add', '-b', 'feat-x', sub, 'HEAD')
            try:
                # The injected file is untracked in parent + not in HEAD → absent in sub.
                present = os.path.exists(os.path.join(sub, 'CODEBASE_RULEBOOK.md'))
                # If absent: worker in sub-worktree can't `cat` it (FEATURE gap, see report).
                # If present: it must still be excluded from add -A.
                if present:
                    _git(sub, 'add', '-A')
                    staged = _git(sub, 'diff', '--cached', '--name-only').stdout.split()
                    self.assertNotIn(
                        'CODEBASE_RULEBOOK.md',
                        staged,
                        msg='rulebook present in sub-worktree AND stageable!',
                    )
                # Record the observed reality for the report.
                self._present = present
            finally:
                _git(d, 'worktree', 'remove', sub, '--force', check=False)

    def test_rulebook_written_into_subworktree_is_excluded(self):
        """If a future change writes the rulebook directly into each sub-worktree cwd,
        the shared common-.git exclude must still block it there."""
        with tempfile.TemporaryDirectory() as d:
            _init_repo(d)
            main._protect_worktree(d)  # one call on parent covers shared common .git
            sub = os.path.join(d, 'sub_wt')
            _git(d, 'worktree', 'add', '-b', 'feat-y', sub, 'HEAD')
            try:
                with open(os.path.join(sub, 'CODEBASE_RULEBOOK.md'), 'w') as f:
                    f.write('# rb in sub\n')
                _git(sub, 'add', '-A')
                staged = _git(sub, 'diff', '--cached', '--name-only').stdout.split()
                self.assertNotIn(
                    'CODEBASE_RULEBOOK.md',
                    staged,
                    msg='sub-worktree add -A staged the rulebook despite shared exclude!',
                )
            finally:
                _git(d, 'worktree', 'remove', sub, '--force', check=False)


class TestPreTrackedFileHole(unittest.TestCase):
    """If the customer's repo ALREADY tracks CODEBASE_RULEBOOK.md, .git/info/exclude does
    NOT untrack it. The runner's overwrite + a tracked-file commit path WOULD commit our
    bytes over the customer's file. This is the documented suspected hole."""

    def test_pretracked_rulebook_overwrite_is_committable(self):
        with tempfile.TemporaryDirectory() as d:
            _init_repo(d)
            # customer authored & committed their own rulebook
            with open(os.path.join(d, 'CODEBASE_RULEBOOK.md'), 'w') as f:
                f.write('# CUSTOMER OWN RULEBOOK\n')
            _git(d, 'add', 'CODEBASE_RULEBOOK.md')
            _git(d, 'commit', '-m', 'customer rulebook')

            main._protect_worktree(d)  # exclude is a no-op for already-tracked files

            # runner injects via the real path: it must DETECT the tracked file and skip,
            # leaving the customer's bytes untouched.
            main._inject_rulebook(d, '# VARIC INJECTED EXPORT\n')

            with open(os.path.join(d, 'CODEBASE_RULEBOOK.md')) as f:
                self.assertEqual(
                    f.read(),
                    '# CUSTOMER OWN RULEBOOK\n',
                    msg='runner clobbered the customer-tracked rulebook!',
                )

            _git(d, 'add', '-A')
            staged = _git(d, 'diff', '--cached', '--name-only').stdout.split()
            self.assertNotIn(
                'CODEBASE_RULEBOOK.md',
                staged,
                msg='injection staged a modification to the customer-tracked rulebook!',
            )


class TestProtectFailureStillWrites(unittest.TestCase):
    """_protect_worktree is best-effort (try/except). If it fails, _run_cell STILL writes
    the rulebook (the write is unconditional on a non-empty export). Probe the exposure:
    a non-git dir → protect no-ops, and the file would be UNprotected."""

    def test_protect_noops_on_non_git_dir(self):
        with tempfile.TemporaryDirectory() as d:
            # not a git repo
            main._protect_worktree(d)  # should log + return, not raise
            exclude = os.path.join(d, '.git', 'info', 'exclude')
            self.assertFalse(
                os.path.exists(exclude), msg='protect created exclude in a non-git dir (unexpected)'
            )


if __name__ == '__main__':
    unittest.main()
