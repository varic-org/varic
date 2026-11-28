"""Test server's "Gives a short labelled answer" check asks the way a workflow Classify step does:
16 tokens with thinking switched off, so a thinking model that obeys the switch passes.

Run from services/:
    python -m unittest credentials_core.checks.tests.test_checks_short_label -v
"""

import unittest

from credentials_core.checks.c_reply import LABEL_CASES
from credentials_core.checks.fake_servers_harness import FakeServer

from .test_checks_servers import rows, run


def label_bodies(fake):
    return [b for b in fake.bodies if LABEL_CASES[0][1] in str(b)]


class AThinkingServerWithASwitch(unittest.TestCase):
    def test_it_passes_on_either_wire(self):
        for fake in (FakeServer(thinks=200), FakeServer(thinks=200, messages=False)):
            with self.subTest(messages=fake.messages):
                self.assertEqual(rows(run(fake))['short_label']['status'], 'passed')
                self.assertTrue(all(b['max_tokens'] == 16 for b in label_bodies(fake)))


class AThinkingServerThatIgnoresTheSwitch(unittest.TestCase):
    def test_it_still_warns(self):
        r = rows(run(FakeServer(thinks=200, switch=False)))['short_label']
        self.assertEqual(r['status'], 'failed')
        self.assertIn('No label inside 16 tokens', r['reason'])


class AStrictServer(unittest.TestCase):
    def test_it_is_asked_again_without_the_switch(self):
        fake = FakeServer(strict=True)
        self.assertEqual(rows(run(fake))['short_label']['status'], 'passed')
        self.assertTrue(any('thinking' not in b for b in label_bodies(fake)))


if __name__ == '__main__':
    unittest.main()
