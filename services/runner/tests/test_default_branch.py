"""The runner's default branch: what the backend sent, else the clone's `origin/HEAD`, never a
silent `main` while a clone can say (R744).

    python3 -m unittest runner.tests.test_default_branch -v
"""

import subprocess
import tempfile
import unittest

from runner import creds


class DefaultBranch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        repo = self.tmp.name
        subprocess.run(['git', 'init', '-q', repo], check=True)
        subprocess.run(
            ['git', 'symbolic-ref', 'refs/remotes/origin/HEAD', 'refs/remotes/origin/trunk'],
            cwd=repo,
            check=True,
        )

    def test_the_backends_branch_wins(self):
        self.assertEqual(
            creds.default_branch({'default_branch': 'develop'}, self.tmp.name), 'develop'
        )

    def test_unsent_is_the_clones_origin_head(self):
        self.assertEqual(creds.default_branch({'default_branch': ''}, self.tmp.name), 'trunk')
        self.assertEqual(creds.default_branch(None, self.tmp.name), 'trunk')

    def test_no_clone_to_ask_is_the_last_resort_main(self):
        with tempfile.TemporaryDirectory() as bare:
            self.assertEqual(creds.default_branch({}, bare), 'main')


if __name__ == '__main__':
    unittest.main()
