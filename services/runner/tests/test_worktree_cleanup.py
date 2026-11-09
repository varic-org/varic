"""A stale worktree directory must be recognised as debris even when a LIVE worktree's
path has it as a prefix.

Reported on PR #451. `_run_cell` decided "is this path registered with git?" with a bare
`path in stdout` against the whole `git worktree list --porcelain` blob. Porcelain lines
carry no trailing delimiter and these paths end in a variable-width job id, so
`/tmp/varic-worktree-7` matched the `worktree /tmp/varic-worktree-71` line of a live job.
The orphan was then left in place, `git worktree add` failed with "already exists", and
job 7 failed infra on every retry — the exact wedge the cleanup was written to end.

No git repo needed: the defect is entirely in the predicate, so the predicate is what is
tested.
"""

import unittest

from runner.main import _worktree_registered

LIVE_71 = (
    'worktree /tmp/varic-worktree-71\n'
    'HEAD 1111111111111111111111111111111111111111\n'
    'branch refs/heads/feat/checkout-j71\n'
    '\n'
    'worktree /Users/dev/repo\n'
    'HEAD 2222222222222222222222222222222222222222\n'
    'branch refs/heads/main\n'
)


class WorktreeRegisteredTest(unittest.TestCase):
    def test_a_prefix_of_a_live_path_is_NOT_registered(self):
        """THE REGRESSION. With the old substring test this returns True and job 7 wedges."""
        self.assertFalse(_worktree_registered(LIVE_71, '/tmp/varic-worktree-7'))

    def test_the_live_worktree_itself_IS_registered(self):
        """The other half: a registered worktree is someone's in-flight work and must never
        be deleted, so the fix must not turn every path into debris."""
        self.assertTrue(_worktree_registered(LIVE_71, '/tmp/varic-worktree-71'))
        self.assertTrue(_worktree_registered(LIVE_71, '/Users/dev/repo'))

    def test_a_path_absent_entirely_is_not_registered(self):
        self.assertFalse(_worktree_registered(LIVE_71, '/tmp/varic-worktree-999'))

    def test_empty_or_failed_listing_is_not_registered(self):
        """`_git(..., check=False)` can return empty stdout. Treating that as 'registered'
        would restore the wedge; treating it as debris only ever clears a directory git does
        not know about."""
        self.assertFalse(_worktree_registered('', '/tmp/varic-worktree-7'))

    def test_a_suffix_match_is_not_enough_either(self):
        """`/varic-worktree-71` is a substring of the live line too — the guard is the WHOLE
        line, not any part of it."""
        self.assertFalse(_worktree_registered(LIVE_71, '/varic-worktree-71'))


if __name__ == '__main__':  # pragma: no cover
    unittest.main()
