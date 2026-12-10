"""A turn that ends on an empty message gets one nudge, not silence (run 6, 2026-12-10: the
model ended twice on nothing, one step from the sign-in, and the run sat at "done")."""

from __future__ import annotations

import unittest

from setup_engine.tests.test_conversation import _VERIFIED, _Harness
from setup_engine.turns import EMPTY_NUDGE, NO_RESULT_NUDGE


class EmptyTurnIsNudged(_Harness, unittest.TestCase):
    def test_an_empty_end_is_told_to_carry_on_and_the_result_counts(self):
        def script(s, prompt):
            if len(s.prompts) == 1:
                s.shell.call('run', {'argv': ['ls']})
                return ''
            return _VERIFIED

        conv = self._conv(script)
        self._start(conv)
        self._wait('done')
        self.assertEqual(self.sessions[0].prompts[1], EMPTY_NUDGE)
        # The reply to the nudge carried the result block, and Varic judged it.
        self.assertEqual(conv.outcome['end_check'], [{'kind': 'file_exists', 'path': 'ready.txt'}])

    def test_only_once_per_message(self):
        def script(s, prompt):
            return ''

        conv = self._conv(script)
        self._start(conv)
        self._wait('done')
        self.assertEqual(sum(p == EMPTY_NUDGE for p in self.sessions[0].prompts), 1)

    def test_words_are_not_an_empty_end(self):
        def script(s, prompt):
            return 'Which port should the app use?' if len(s.prompts) == 1 else 'ok'

        conv = self._conv(script)
        self._start(conv)
        self._wait('waiting')
        self.assertNotIn(EMPTY_NUDGE, self.sessions[0].prompts)


class UnfinishedTurnIsNudged(_Harness, unittest.TestCase):
    """Run 7, 2026-12-10: work done, then "All required services are running." -- no result
    block, no runbook, no sign-in checked, and the run sat at "done"."""

    def test_work_then_prose_with_no_result_is_told_to_finish(self):
        def script(s, prompt):
            if len(s.prompts) == 1:
                s.shell.call('run', {'argv': ['touch', 'made.txt']})
                return 'All required services are running.'
            return _VERIFIED

        conv = self._conv(script)
        self._start(conv)
        self._wait('done')
        self.assertEqual(self.sessions[0].prompts[1], NO_RESULT_NUDGE)
        self.assertEqual(conv.outcome['end_check'], [{'kind': 'file_exists', 'path': 'ready.txt'}])

    def test_an_answer_with_no_work_is_left_alone(self):
        def script(s, prompt):
            s.shell.call('run', {'argv': ['ls']})
            return 'The app listens on port 8000.'

        conv = self._conv(script)
        self._start(conv)
        self._wait('done')
        self.assertNotIn(NO_RESULT_NUDGE, self.sessions[0].prompts)

    def test_work_then_a_question_is_a_card_not_a_nudge(self):
        def script(s, prompt):
            if len(s.prompts) == 1:
                s.shell.call('run', {'argv': ['touch', 'made.txt']})
                return 'Which port should the app use?'
            return 'ok'

        conv = self._conv(script)
        self._start(conv)
        self._wait('waiting')
        self.assertNotIn(NO_RESULT_NUDGE, self.sessions[0].prompts)


if __name__ == '__main__':
    unittest.main()
