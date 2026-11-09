"""Two checkouts on one machine must not share a merge worktree.

`mergecell` puts each stream's merge checkout in `<managed dir>/merge-<stream_id>`, and a
stream id is unique only within ONE database. A developer running two git worktrees runs
two stacks, two databases, and both number streams from 1 — so before this, both landed on
`~/.varic/stream-worktrees/merge-1`. The second merge would then check out its branch over
the first one's working tree, mid-merge, with nothing said.

`VARIC_TAG` is the per-checkout suffix the runner's other scratch paths already use. Empty
is the default and every deployed box, where one runner serves one database and the ids are
genuinely unique — so the untagged path must stay byte-identical.

python3 -m unittest runner.tests.test_merge_worktree_isolation -v
"""

import os
import unittest

from runner import main


class MergeWorktreeIsolation(unittest.TestCase):
    def setUp(self):
        self._saved = os.environ.get('VARIC_TAG')
        os.environ.pop('VARIC_TAG', None)

    def tearDown(self):
        if self._saved is None:
            os.environ.pop('VARIC_TAG', None)
        else:
            os.environ['VARIC_TAG'] = self._saved

    def test_an_untagged_runner_keeps_the_original_path(self):
        """The no-op case, and the one that matters most: a deployed box and a plain
        clone must land exactly where they always did."""
        expected = os.path.join(os.path.expanduser('~'), '.varic', 'stream-worktrees')
        self.assertEqual(main._managed_worktree_dir(), expected)

    def test_two_tagged_runners_never_share_a_directory(self):
        os.environ['VARIC_TAG'] = '-alpha'
        alpha = main._managed_worktree_dir()
        os.environ['VARIC_TAG'] = '-beta'
        beta = main._managed_worktree_dir()
        self.assertNotEqual(alpha, beta)
        # And neither may collide with an UNTAGGED runner on the same box — a third
        # checkout left on the default is the likeliest real arrangement.
        os.environ.pop('VARIC_TAG')
        self.assertNotIn(main._managed_worktree_dir(), {alpha, beta})

    def test_the_same_stream_id_in_two_checkouts_is_two_directories(self):
        """The actual failure: stream 1 exists in both databases."""
        os.environ['VARIC_TAG'] = '-alpha'
        a = os.path.join(main._managed_worktree_dir(), 'merge-1')
        os.environ['VARIC_TAG'] = '-beta'
        b = os.path.join(main._managed_worktree_dir(), 'merge-1')
        self.assertNotEqual(a, b)

    def test_the_directory_is_created_and_usable(self):
        os.environ['VARIC_TAG'] = '-unittest-probe'
        d = main._managed_worktree_dir()
        try:
            self.assertTrue(os.path.isdir(d))
        finally:
            os.rmdir(d)


if __name__ == '__main__':
    unittest.main()
