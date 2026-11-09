"""A process signal on a laptop asks, in Manual and in Auto (owner's default, 2026-10-25).

`kill`, `pkill`, `killall`, `fkill`, `fuser -k`, `npx kill-port` and a service manager's stop
(`systemctl stop|kill|restart`, `launchctl kill|stop|bootout`) stop a process varic cannot tell is
this run's -- on a laptop that can be the person's own editor or database. A throwaway cage still
runs them: it has nothing of anyone's to stop. `fuser` without `-k`, `kill -l`, a liveness probe
(`kill -0`) and a kill of only this shell's jobs (`kill %1`, `kill $!`) still run.

Pure functions: nothing here executes.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_classify_signals -v
"""

from __future__ import annotations

import unittest

from setup_core import vocab
from setup_core.ask_copy import always_asks, grant_key, permission_question
from setup_core.classify import classify
from setup_core.vocab import ASK, RUN

ROOT = '/work/app'

SIGNALS = [
    ['kill', '4242'],
    ['kill', '-9', '4242'],
    ['kill', '-TERM', '4242'],
    ['pkill', '-f', 'next dev'],
    ['killall', 'node'],
    ['fuser', '-k', '3000/tcp'],
    ['fuser', '--kill', '3000/tcp'],
    ['fuser', '-km', '/work/app'],
    ['fuser', '-n', 'tcp', '-k', '3000'],
    ['xargs', 'kill', '-9'],
    ['env', 'pkill', 'node'],
    ['kill', '%1', '4242'],
    ['fkill', 'node'],
    ['npx', 'kill-port', '3000'],
    ['npx', '-y', 'kill-port', '3000'],
    ['npx', 'fkill', ':3000'],
    ['systemctl', 'stop', 'postgresql'],
    ['systemctl', '--user', 'restart', 'app'],
    ['systemctl', 'kill', 'app'],
    ['launchctl', 'stop', 'com.example.app'],
    ['launchctl', 'kill', 'TERM', 'gui/501/com.example.app'],
    ['launchctl', 'bootout', 'gui/501/com.example.app'],
]

#: Lists, probes liveness, or signals only this shell's own jobs.
HARMLESS = [
    ['fuser', '3000/tcp'],
    ['fuser', '-v', '-n', 'tcp', '3000'],
    ['kill', '-l'],
    ['kill', '-0', '4242'],
    ['kill', '-s', '0', '4242'],
    ['kill', '%1'],
    ['kill', '-9', '%1'],
    ['kill', '-s', 'TERM', '%2'],
    ['kill', '$!'],
    ['systemctl', 'status', 'postgresql'],
    ['launchctl', 'list'],
    ['npx', 'vite'],
]


class ProcessSignalTest(unittest.TestCase):
    def test_it_asks_on_a_laptop_with_the_reason_on_the_card(self):
        for argv in SIGNALS:
            with self.subTest(argv=argv):
                verdict, reason = classify(argv, repo_root=ROOT)
                self.assertEqual(verdict, ASK)
                self.assertIn("varic cannot tell is this run's", reason)

    def test_auto_never_covers_it_and_no_earlier_yes_does(self):
        for argv in SIGNALS:
            with self.subTest(argv=argv):
                self.assertTrue(always_asks(argv, root=ROOT))
                self.assertEqual(grant_key(argv, root=ROOT), ' '.join(argv))

    def test_a_throwaway_cage_still_runs_it(self):
        for argv in SIGNALS:
            with self.subTest(argv=argv):
                self.assertEqual(classify(argv, repo_root=ROOT, disposable=True)[0], RUN)

    def test_listing_probing_and_own_jobs_still_run(self):
        for argv in HARMLESS:
            with self.subTest(argv=argv):
                self.assertEqual(classify(argv, repo_root=ROOT)[0], RUN)
                self.assertFalse(always_asks(argv, root=ROOT))

    def test_the_card_says_it_stops_a_process(self):
        self.assertEqual(
            permission_question(['pkill', '-f', 'next dev']),
            'Stop a process on this Mac with `pkill -f next dev`?',
        )

    def test_the_verdict_change_is_stamped(self):
        self.assertGreaterEqual(vocab.CLASSIFIER_VERSION, 8)


if __name__ == '__main__':
    unittest.main()
