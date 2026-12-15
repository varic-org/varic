"""The engine's rules: order, skips, the clock, Stop, a crashing check, and the roll-up.

Run from services/:
    python -m unittest credentials_core.checks.tests.test_checks_engine -v
"""

import json
import threading
import time
import unittest
from unittest import mock

from credentials_core import checks, serverprobe
from credentials_core.checks import catalog, engine
from credentials_core.checks.fake_servers_harness import FakeServer, serving
from credentials_core.checks.result import tally

LOCAL = 'http://localhost:11434'


def _ctx(**kw):
    return checks.Ctx(LOCAL, '', private_ok=True, kit=checks.plain(), **kw)


def _row(id, tier, status, reason='', passed=None, total=None):
    return {
        'id': id,
        'tier': tier,
        'status': status,
        'reason': reason,
        'passed': passed,
        'total': total,
    }


class TheClock(unittest.TestCase):
    def test_a_spent_clock_skips_everything_left_as_time_ran_out(self):
        with serving(FakeServer()):
            report = checks.run(_ctx(until=time.monotonic() - 1))
        reasons = {r['reason'] for r in report['rows']}
        self.assertEqual(reasons, {'Time ran out'})
        # D1: a required check the clock never reached blocks Save ("test again").
        required = [r['id'] for r in report['rows'] if r['tier'] == 'required']
        self.assertEqual(report['verdict'], checks.NOT_READY)
        self.assertEqual(report['unfinished'], required)
        self.assertEqual(report['blocking'], required)

    def test_every_required_check_runs_before_anything_that_only_warns(self):
        tiers = [c.tier for c in catalog.ordered()]
        self.assertEqual(tiers, sorted(tiers, key=['required', 'recommended', 'optional'].index))

    def test_the_clock_is_twenty_minutes(self):
        self.assertEqual(serverprobe.TOTAL_BUDGET_S, 1200)

    def test_the_whole_run_keeps_the_ten_minute_ceiling(self):
        # R551: the one clock is never shrunk.
        self.assertGreaterEqual(serverprobe.TOTAL_BUDGET_S, 600)


class Stop(unittest.TestCase):
    def test_stop_mid_run_skips_the_rest_as_stopped(self):
        seen = []

        def cancelled():
            return len(seen) >= 6

        with serving(FakeServer()):
            report = checks.run(_ctx(cancelled=cancelled), on_result=seen.append)
        statuses = [r['status'] for r in report['rows']]
        self.assertEqual(statuses[:6], ['passed'] * 6)
        self.assertEqual({r['reason'] for r in report['rows'][6:]}, {'Stopped'})
        self.assertEqual(report['verdict'], checks.STOPPED_VERDICT)

    def test_stop_ends_a_request_waiting_on_a_silent_server(self):
        # F5: a cold model that never answers must not hold a stopped run for minutes.
        release = threading.Event()
        self.addCleanup(release.set)
        fake = FakeServer()
        pressed = []

        def handler(request):
            if request.method == 'POST' and request.url.path == '/v1/messages':
                body = json.loads(request.content)
                if body.get('max_tokens') != 1:  # past the one-token wire check: a real ask
                    pressed.append(time.monotonic())
                    release.wait(10)
            return fake(request)

        with serving(handler):
            start = time.monotonic()
            report = checks.run(_ctx(cancelled=lambda: bool(pressed)))
        self.assertLess(time.monotonic() - start, 3)
        r = {x['id']: x for x in report['rows']}
        self.assertEqual(r['plain_reply']['reason'], 'Stopped')
        self.assertEqual(report['verdict'], checks.STOPPED_VERDICT)

    def test_rows_are_reported_as_they_settle(self):
        seen = []
        with serving(FakeServer()):
            checks.run(_ctx(), on_result=seen.append)
        self.assertEqual([r['id'] for r in seen], [c.id for c in catalog.ordered()])


class ACheckThatRaises(unittest.TestCase):
    def test_it_fails_blocks_and_the_run_goes_on(self):
        def broken(ctx):
            raise KeyError('boom')

        target = catalog.REGISTRY['tool_choice']
        patched = dict(
            catalog.REGISTRY, tool_choice=target.__class__(**{**target.__dict__, 'run': broken})
        )
        with mock.patch.object(catalog, 'REGISTRY', patched), serving(FakeServer()):
            report = checks.run(_ctx())
        r = {x['id']: x for x in report['rows']}
        self.assertEqual(r['tool_choice']['status'], 'failed')
        self.assertEqual(
            r['tool_choice']['reason'],
            'This check could not run — a fault in Varic, not your server. Test again.',
        )
        self.assertIn('tool_choice', report['blocking'])
        self.assertEqual(r['tool_result']['status'], 'passed')


class ThreeCases(unittest.TestCase):
    def test_the_n_of_3_rule(self):
        P, F, I = 'passed', 'failed', 'inconclusive'
        for cases, want in (
            ((P, P, P), P),
            ((P, P, F), P),
            ((P, F, F), F),
            ((F, F, F), F),
            ((P, P, I), I),
            ((P, F, I), F),
            ((P, I, I), I),
            ((I, I, I), I),
            ((F, F, I), F),
        ):
            with self.subTest(cases=cases):
                r = tally('x', [(c, c) for c in cases], [])
                self.assertEqual(r.status, want)
                self.assertEqual(r.passed, cases.count(P))


class TheRollUp(unittest.TestCase):
    def test_only_a_failed_required_check_blocks(self):
        rows = [
            _row('tool_call', 'required', 'failed'),
            _row('streaming', 'recommended', 'failed'),
            _row('images', 'optional', 'failed'),
        ]
        out = engine.rollup(rows)
        self.assertEqual(out['blocking'], ['tool_call'])
        self.assertEqual(out['verdict'], checks.NOT_READY)

    def test_warnings_by_kind(self):
        rows = [
            _row('agent_path', 'required', 'unsupported'),
            _row('plain_reply', 'required', 'inconclusive'),
            _row('tool_choice', 'required', 'passed', passed=2, total=3),
            _row('streaming', 'recommended', 'inconclusive'),
            _row('speed', 'recommended', 'skipped', 'Time ran out'),
            _row('window', 'required', 'skipped', 'Time ran out'),
            _row('images', 'optional', 'failed'),
            _row('multi_turn', 'optional', 'passed', passed=1, total=3),
        ]
        out = engine.rollup(rows)
        self.assertEqual(out['verdict'], checks.NOT_READY)
        # "Runs agents" Unsupported blocks like a failure (H1, E3).
        self.assertEqual(out['blocking'], ['agent_path', 'window'])
        self.assertEqual(out['unfinished'], ['window'])
        self.assertEqual(
            [(w['id'], w['kind']) for w in out['warnings']],
            [
                ('plain_reply', 'unconfirmed'),
                ('tool_choice', 'partial'),
                ('streaming', 'recommended'),
                ('speed', 'time_ran_out'),
            ],
        )

    def test_all_passed_is_ready(self):
        self.assertEqual(engine.rollup([_row('a', 'required', 'passed')])['verdict'], checks.READY)


class TheLegacyProjection(unittest.TestCase):
    """The run read as the `Verdict`-shaped fields a save stores (`api/endpoint.save_endpoint`)."""

    def test_every_listed_chat_model_gets_a_compat_entry(self):
        with serving(FakeServer(models=('a', 'b'))):
            legacy = checks.run(_ctx())['legacy']
        self.assertTrue(legacy['ok'], legacy['error'])
        self.assertEqual(legacy['models'], ['a', 'b'])
        self.assertEqual(set(legacy['compat']['models']), {'a', 'b'})
        for entry in legacy['compat']['models'].values():
            for key in ('tools', 'window', 'window_source', 'accepts', 'needs', 'verdict'):
                self.assertIn(key, entry)

    def test_a_refusal_carries_the_connect_sentence_and_no_record(self):
        with serving(FakeServer(listing=False)):
            legacy = checks.run(_ctx())['legacy']
        self.assertFalse(legacy['ok'])
        self.assertEqual(legacy['error'], serverprobe.NO_LISTING_NO_MODEL.format(code=404))
        self.assertTrue(legacy['needs_model'])
        self.assertEqual(legacy['compat'], {})


class TheStoredSummary(unittest.TestCase):
    def test_statuses_only_never_evidence(self):
        with serving(FakeServer()):
            report = checks.run(_ctx())
        kept = checks.summary(report, '2026-10-18T00:00:00+00:00')
        self.assertEqual(kept['tested_model'], 'qwen3:8b')
        self.assertEqual(
            kept['statuses']['tool_choice'], {'status': 'passed', 'passed': 3, 'total': 3}
        )
        self.assertNotIn("'requests'", repr(kept))
        self.assertNotIn('POST', repr(kept))


class TheCatalogBeforeARun(unittest.TestCase):
    def test_no_explanation_carries_a_placeholder(self):
        import re

        for row in checks.catalog_rows():
            self.assertIsNone(re.search(r'\{\w+\}', row['explain']), row['id'])


class EveryRequestIsCounted(unittest.TestCase):
    def test_the_count_is_every_request_the_server_saw(self):
        fake = FakeServer()
        with serving(fake):
            report = checks.run(_ctx())
        self.assertEqual(report['requests'], len(fake.seen))


class ThePlainHttpNote(unittest.TestCase):
    """R797 item 5: said on a run whose cloud address the server accepted over plain http."""

    def _report(self, url, judged):
        ctx = checks.Ctx(url, '', private_ok=False, kit=checks.plain(), until=time.monotonic() - 1)
        with mock.patch.object(engine.urlguard, 'judge', return_value=judged):
            return checks.run(ctx)

    def test_accepted_plain_http_carries_it_https_and_a_refusal_do_not(self):
        report = self._report('http://qa.corp.example:8000', (None, ('10.20.3.4',)))
        self.assertEqual(
            report['http_note'],
            "Plain http: traffic to qa.corp.example isn't encrypted inside your network.",
        )
        self.assertNotIn(
            'http_note', self._report('https://qa.corp.example', (None, ('10.20.3.4',)))
        )
        self.assertNotIn('http_note', self._report('http://qa.corp.example', ('Refused.', ())))


if __name__ == '__main__':
    unittest.main()
