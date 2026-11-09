"""A laptop run checks its own dev server without asking anybody (Run 2, 2026-09-28).

Thirteen cards in one run were read-only probes of the server setup itself had started. A plain
`curl`/`wget` of localhost runs; its output lands on stdout or in the run's scratch folder. Output
aimed at /tmp is not put to the person either: the agent is told where scratch files go.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_classify_scratch -v
"""

from __future__ import annotations

import unittest

from setup_core.classify import classify
from setup_core.vocab import ASK, RUN, STOP

ROOT = '/work/varic-setup-abc'
SCRATCH = '.varic-scratch'


class OwnServerChecks(unittest.TestCase):
    def verdict(self, argv, scratch=SCRATCH):
        return classify(argv, repo_root=ROOT, scratch=scratch)

    def test_a_plain_curl_of_localhost_runs(self):
        for argv in (
            ['curl', '-s', 'http://localhost:3123/'],
            ['curl', '-sI', 'http://127.0.0.1:3123/login'],
            ['wget', '-qO-', 'http://localhost:4181/'],
        ):
            self.assertEqual(self.verdict(argv)[0], RUN, argv)

    def test_output_into_the_scratch_folder_runs(self):
        argv = ['curl', '-s', 'http://localhost:3123/', '-o', '.varic-scratch/home.html']
        self.assertEqual(self.verdict(argv)[0], RUN)

    def test_output_to_tmp_is_not_asked_and_names_the_scratch_folder(self):
        for argv in (
            ['curl', '-s', 'http://localhost:3123/', '-o', '/tmp/homepage.html'],
            ['wget', '-q', '-O', '/tmp/x.html', 'http://localhost:3123/'],
            ['curl', '-s', '--output=/private/tmp/x', 'http://localhost:3123/'],
        ):
            verdict, reason = self.verdict(argv)
            self.assertEqual(verdict, STOP, argv)
            self.assertIn(SCRATCH, reason)

    def test_a_remote_host_still_asks(self):
        argv = ['curl', '-s', 'https://example.com/', '-o', '/tmp/x']
        self.assertEqual(self.verdict(argv)[0], ASK)

    def test_without_a_scratch_folder_nothing_changes(self):
        argv = ['curl', '-s', 'http://localhost:3123/', '-o', '/tmp/homepage.html']
        self.assertEqual(classify(argv, repo_root=ROOT)[0], ASK)


if __name__ == '__main__':
    unittest.main()
