"""Git that only reads runs without a card (R439: "changes your repository" was a false alarm on
`git remote -v`); git that writes still asks; a database client aimed elsewhere through its
environment asks.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_classify_git_read -v
"""

import unittest

from setup_core.classify import classify
from setup_core.vocab import ASK, RUN


class GitReadTest(unittest.TestCase):
    def test_reads_run(self):
        for argv in (
            ['git', 'remote', '-v'],
            ['git', 'remote'],
            ['git', 'remote', 'get-url', 'origin'],
            ['git', 'ls-tree', 'HEAD'],
            ['git', 'log', '--oneline'],
            ['git', 'status'],
            ['git', 'diff'],
            ['git', 'show', 'HEAD'],
            ['git', 'rev-parse', 'HEAD'],
        ):
            with self.subTest(argv=argv):
                self.assertEqual(classify(argv, repo_root='/r')[0], RUN)

    def test_writes_ask(self):
        for argv in (
            ['git', 'remote', 'add', 'x', 'y'],
            ['git', 'remote', 'set-url', 'origin', 'y'],
            ['git', 'push'],
            ['git', 'branch', '-D', 'main'],
            ['git', 'stash', 'drop'],
        ):
            with self.subTest(argv=argv):
                self.assertEqual(classify(argv, repo_root='/r')[0], ASK)


class DatabaseThroughEnvTest(unittest.TestCase):
    def test_an_env_prefix_that_points_a_client_elsewhere_asks(self):
        verdict, _ = classify(
            ['env', 'PGHOST=db.prod.example.com', 'psql', '-c', 'select 1'], repo_root='/r'
        )
        self.assertEqual(verdict, ASK)

    def test_a_conninfo_host_or_service_elsewhere_asks(self):
        for argv in (['psql', 'host=db.prod dbname=app'], ['psql', 'service=prod']):
            with self.subTest(argv=argv):
                self.assertEqual(classify(argv, repo_root='/r')[0], ASK)


if __name__ == '__main__':
    unittest.main()
