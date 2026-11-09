"""Test server's "Samples its answers" check: a server that decodes greedily (temperature 0)
warns, one that samples passes, one that errors or times out is inconclusive — and none of
it ever blocks Save.

Run from services/:
    python -m unittest credentials_core.checks.tests.test_checks_sampling -v
"""

import unittest

from credentials_core import checks
from credentials_core.checks.fake_servers_harness import FakeServer

from .test_checks_servers import rows, run


class AServerThatSamples(unittest.TestCase):
    def test_it_passes_on_either_wire(self):
        for fake in (FakeServer(), FakeServer(messages=False)):
            with self.subTest(messages=fake.messages):
                self.assertEqual(rows(run(fake))['sampling']['status'], 'passed')

    def test_it_is_a_recommended_row_after_the_other_recommended_ones(self):
        ids = [(r['id'], r['tier']) for r in run(FakeServer())['rows']]
        at = ids.index(('sampling', 'recommended'))
        self.assertEqual(ids[at - 1], ('short_label', 'recommended'))
        self.assertTrue(all(t == 'optional' for _, t in ids[at + 1 :]))

    def test_it_asks_twice_without_a_temperature(self):
        fake = FakeServer()
        run(fake)
        asked = [b for b in fake.bodies if 'new fruit' in str(b['messages'])]
        self.assertEqual(len(asked), 2)
        for body in asked:
            self.assertNotIn('temperature', body)
            self.assertLessEqual(body['max_tokens'], 64)


class AGreedyServer(unittest.TestCase):
    def test_it_warns_with_the_fix(self):
        for fake in (FakeServer(sampling='greedy'), FakeServer(sampling='greedy', messages=False)):
            with self.subTest(messages=fake.messages):
                report = run(fake)
                r = rows(report)['sampling']
                self.assertEqual(r['status'], 'failed')
                self.assertIn('temperature 0', r['reason'])
                self.assertIn('--temp 1.0 --top-p 0.95 --top-k 20', r['reason'])
                self.assertIn('generation_config.json', r['reason'])
                self.assertEqual(len(r['requests']), 2)

    def test_it_never_blocks_save(self):
        report = run(FakeServer(sampling='greedy'))
        self.assertEqual(report['verdict'], checks.WARNINGS)
        self.assertEqual(report['blocking'], [])
        self.assertIn({'id': 'sampling', 'kind': 'recommended'}, report['warnings'])


class AServerThatErrorsOnTheQuestion(unittest.TestCase):
    def test_it_is_inconclusive_and_does_not_block(self):
        report = run(FakeServer(sampling='broken'))
        r = rows(report)['sampling']
        self.assertEqual(r['status'], 'inconclusive')
        self.assertIn('HTTP 500', r['reason'])
        self.assertEqual(report['blocking'], [])
        self.assertEqual(report['verdict'], checks.WARNINGS)

    def test_a_strict_server_is_asked_again_without_the_thinking_switch(self):
        fake = FakeServer(strict=True)
        r = rows(run(fake))['sampling']
        self.assertEqual(r['status'], 'passed')


if __name__ == '__main__':
    unittest.main()
