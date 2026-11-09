"""Slice 6 (QM_SLICE_6_MEMORY_BENCH.md): bench mechanics, offline.
The judge/distill model calls are stubbed — the bench's --live path is an eval
run by hand, never CI. Run: python3 -m unittest runner.tests.test_memory_bench
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
try:
    import memory_bench as mb
except ImportError:
    from runner import memory_bench as mb


class FixtureTest(unittest.TestCase):
    def test_all_blueprint_fixtures_load_and_validate(self):
        fixtures = mb.load_fixtures()
        self.assertEqual(
            [f['id'] for f in fixtures],
            [
                'inference-bait',
                'noise-heavy-debugging',
                'secrets-exclusion',
                'stale-fact-supersession',
            ],
        )
        for f in fixtures:
            self.assertTrue(f['tickets'], f['id'])

    def test_malformed_fixture_raises(self):
        import json
        import tempfile

        d = tempfile.mkdtemp()
        with open(os.path.join(d, 'bad.json'), 'w') as fh:
            json.dump({'id': 'x'}, fh)
        with self.assertRaises(ValueError):
            mb.load_fixtures(d)


class CaptureTest(unittest.TestCase):
    def test_deterministic_capture_blocked_and_findings(self):
        lessons = mb.deterministic_lessons(
            {
                'id': 'T-1',
                'status': 'BLOCKED',
                'notes': 'npm install failed',
                'findings': ['off-by-one in pagination'],
            }
        )
        kinds = [(les['kind'], les['tags'][0]) for les in lessons]
        self.assertEqual(kinds, [('avoid', 'blocked'), ('avoid', 'review')])

    def test_clean_done_ticket_captures_nothing_deterministically(self):
        self.assertEqual(
            mb.deterministic_lessons(
                {'id': 'T-2', 'status': 'done', 'notes': 'fine', 'findings': []}
            ),
            [],
        )

    def test_replay_dedupes_across_tickets_and_adds_distilled(self):
        fixture = {
            'id': 'x',
            'description': '',
            'tickets': [
                {'id': 'a', 'status': 'done', 'findings': ['same finding']},
                {'id': 'b', 'status': 'done', 'findings': ['same finding']},
            ],
        }
        distill = lambda t: [
            {
                'kind': 'prefer',
                'title': f'distilled {t["id"]}',  # noqa: E731
                'body': '',
                'tags': [],
            }
        ]
        det = mb.replay_corpus(fixture, 'deterministic-only', distill)
        self.assertEqual(len(det), 1)  # deduped, distill NOT called for this config
        both = mb.replay_corpus(fixture, 'deterministic+distilled', distill)
        self.assertEqual(len(both), 3)  # 1 deduped finding + 2 distilled


class JudgeParsingTest(unittest.TestCase):
    def test_verdict_parsed_and_clamped(self):
        v = mb.parse_judge_verdict(
            'noise {"signalToNoise": 14, "staleness": -2, '
            '"inferenceVsObservation": 7.6, "notes": "ok"} trailing'
        )
        self.assertEqual(
            v, {'signalToNoise': 10, 'staleness': 0, 'inferenceVsObservation': 8, 'notes': 'ok'}
        )

    def test_no_json_raises(self):
        with self.assertRaises(ValueError):
            mb.parse_judge_verdict('the model rambled with no JSON')

    def test_summarize_and_table(self):
        results = [
            {
                'config': 'a',
                'fixture': 'f1',
                'verdict': {'signalToNoise': 8, 'staleness': 6, 'inferenceVsObservation': 10},
            },
            {
                'config': 'a',
                'fixture': 'f2',
                'verdict': {'signalToNoise': 6, 'staleness': 6, 'inferenceVsObservation': 6},
            },
            {
                'config': 'b',
                'fixture': 'f1',
                'verdict': {'signalToNoise': 2, 'staleness': 2, 'inferenceVsObservation': 2},
            },
        ]
        rows = mb.summarize(results)
        self.assertEqual(rows[0]['config'], 'a')  # best-overall first
        self.assertEqual(rows[0]['signalToNoise'], 7.0)
        table = mb.format_table(rows)
        self.assertIn('signal/noise', table)
        self.assertIn('a', table.splitlines()[2])

    def test_dry_run_end_to_end_no_model(self):
        results = mb.run_bench(live=False)
        self.assertEqual(results, [])  # dry run judges nothing — and calls no model


if __name__ == '__main__':
    unittest.main()
