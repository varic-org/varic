"""Why a result was not saved is the check that failed, in words for the person reading the
page (a real run, 2026-10-04: the page said "it never worked here" and the stored reason
blamed a stop the agent had undone, while the app's own failure was shown to nobody).

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_frames -v
"""

from __future__ import annotations

import unittest

from setup_core import transcript as tx
from setup_core.frames import done_frame

DOWN = {'kind': 'http_ok', 'passed': False, 'detail': 'http://localhost:8888/ did not answer'}
FAILED = {
    'verified': False,
    'end_check': [{'kind': 'http_ok', 'url': 'http://localhost:8888/'}],
    'end_details': [DOWN],
    'problems': [],
}


class WhyNotRecordedTest(unittest.TestCase):
    def test_a_failed_check_is_the_reason(self):
        why = done_frame(FAILED)['why_not_recorded']
        self.assertEqual(
            why, "the app did not pass Varic's check: http://localhost:8888/ did not answer"
        )

    def test_the_check_outranks_what_else_was_wrong_with_the_answer(self):
        why = done_frame({**FAILED, 'problems': ['stopped `web` before the check']})[
            'why_not_recorded'
        ]
        self.assertIn('did not answer', why)
        self.assertNotIn('stopped `web`', why)

    def test_it_is_the_first_failure_and_a_count_of_the_rest(self):
        why = done_frame({**FAILED, 'exited': ['`worker` exited (code 1)']})['why_not_recorded']
        self.assertTrue(why.endswith('did not answer (+1 more)'), why)

    def test_it_is_one_bounded_line(self):
        long = {
            'passed': False,
            'detail': 'pytest exited 1: ' + 'x' * 900 + '\n  File zz\nKeyError',
        }
        why = done_frame({'end_details': [long] * 5})['why_not_recorded']
        self.assertNotIn('\n', why)
        self.assertNotIn('KeyError', why)
        self.assertLess(len(why), 260)
        self.assertTrue(why.endswith('… (+4 more)'), why[-20:])

    def test_a_check_with_no_detail_still_reads_as_words(self):
        why = done_frame({'end_details': [{'passed': False}]})['why_not_recorded']
        self.assertNotIn('None', why)
        self.assertTrue(why.endswith('a check failed'), why)
        named = {'passed': False, 'detail': 'port 8000 is closed'}
        why = done_frame({'end_details': [{'passed': False, 'detail': ''}, named]})
        self.assertTrue(why['why_not_recorded'].endswith(': port 8000 is closed'), why)

    def test_a_failing_commands_output_never_reaches_it(self):
        ran = {
            'kind': 'cmd_exit_zero',
            'passed': False,
            'detail': 'pytest exited 1: sk-live-zz0123456789abcdef in settings\nKeyError',
        }
        frame = done_frame({'end_details': [ran]})
        self.assertEqual(
            frame['why_not_recorded'], "the app did not pass Varic's check: pytest exited 1"
        )
        history: list = []
        tx.add(history, {'event': 'done', 'frame': frame})
        self.assertNotIn('sk-live', tx.digest(history))
        self.assertNotIn('sk-live', str([e for e in history if e['kind'] == 'verdict']))

    def test_it_never_ends_on_a_full_stop_the_page_adds_its_own(self):
        stop = 'stopped `web` before the check ran. Start it and leave it up.'
        for out in ({'problems': [stop]}, {'end_details': [{'passed': False, 'detail': stop}]}):
            self.assertFalse(done_frame(out)['why_not_recorded'].endswith('.'), out)

    def test_it_is_never_said_in_the_agents_words(self):
        why = done_frame({'problems': ['setup-result is not valid JSON']})['why_not_recorded']
        self.assertNotIn('agent', why)
        self.assertIn('setup-result is not valid JSON', why)

    def test_blocked_and_down_now_keep_their_own_reasons(self):
        self.assertEqual(
            done_frame({**FAILED, 'blocked_by': 'needs your VPN'})['why_not_recorded'],
            'needs your VPN',
        )
        self.assertIn(
            'worked earlier', done_frame({**FAILED, 'down_now': True})['why_not_recorded']
        )


class TheNextRunIsToldWhyTest(unittest.TestCase):
    def test_a_resumed_run_reads_the_check_that_failed(self):
        history: list = []
        tx.add(history, tx.wire({'event': 'done', 'outcome': FAILED}))
        self.assertIn('did not answer', tx.digest(history))


if __name__ == '__main__':
    unittest.main()
