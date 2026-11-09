"""A verified result outlives the run that produced it (Run 2, 2026-09-28).

p5 was Verified with a Save button; Cmd+Q, relaunch, and there was nothing to save -- the
transcript kept only the verdict's flags. It keeps the runbook and its plan now, so the page
rebuilt from `/setup/status/` offers Save again. And a conversation's result carries no
"refused, ask again" list: every command it wanted was its own card already.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_transcript_result -v
"""

from __future__ import annotations

import unittest

from setup_core import transcript as tx
from setup_core.frames import done_frame

OUT = {
    'verified': True,
    'runbook': '# How to run\n\n1. npm ci',
    'app_url': 'http://localhost:4181',
    'end_check': [{'kind': 'http_ok', 'url': 'http://localhost:4181/'}],
    'invented': [],
    'commands': [
        {'argv': ['npm', 'ci'], 'verdict': 'run', 'exit_code': 0},
        {'argv': ['curl', '-o', '/tmp/x'], 'verdict': 'ask', 'refused': 'outside'},
    ],
    'asked_live': True,
}


def build(*events):
    out: list = []
    for ev in events:
        tx.add(out, tx.wire(ev))
    return out


class ResultSurvives(unittest.TestCase):
    def test_the_verdict_keeps_what_save_needs(self):
        (verdict,) = [e for e in build({'event': 'done', 'outcome': OUT}) if e['kind'] == 'verdict']
        self.assertEqual(verdict['runbook'], OUT['runbook'])
        self.assertEqual(verdict['end_check'], OUT['end_check'])
        self.assertEqual(verdict['commands'], OUT['commands'])
        self.assertEqual(verdict['invented'], [])

    def test_only_the_latest_verdict_keeps_its_runbook(self):
        older = {**OUT, 'runbook': '# Old'}
        t = build({'event': 'done', 'outcome': older}, {'event': 'done', 'outcome': OUT})
        verdicts = [e for e in t if e['kind'] == 'verdict']
        self.assertNotIn('runbook', verdicts[0])
        self.assertEqual(verdicts[1]['runbook'], OUT['runbook'])

    def test_a_conversation_result_asks_nothing_again(self):
        self.assertEqual(done_frame(OUT)['asks'], [])
        self.assertEqual(len(done_frame({**OUT, 'asked_live': False})['asks']), 1)


class TheAppClosed(unittest.TestCase):
    def test_a_run_the_app_closed_on_says_so(self):
        t = build({'event': 'said', 'text': 'building'})
        tx.closed(t)
        self.assertEqual(tx.state(t, running=False), tx.STOPPED)
        self.assertEqual(t[-1]['why'], tx.APP_CLOSED)


if __name__ == '__main__':
    unittest.main()
