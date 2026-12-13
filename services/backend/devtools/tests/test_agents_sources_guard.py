"""What stops an agent's source calls (R777): loops, error streaks, a source's own rate limit, the
bucket and the backstop. The guard is pure, so these run on its state with a fake clock.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_sources_guard"""

import re
import unittest
from datetime import UTC, datetime, timedelta
from unittest import mock

from devtools import agents_sources_guard as guard
from devtools.agents_sources_guard import Answer, Call

T0 = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)
ASK = Call('Sentry', 'search_issues', {'query': 'boom'})


class Turn:
    """One turn's guard state, a call at a time, `step` apart."""

    def __init__(self, step=timedelta(seconds=10)):
        self.state, self.now, self.step = {}, T0, step

    def run(self, call=ASK, answer='2 issues', failed=False, **limit):
        self.now += self.step
        self.state, refused = guard.admit(self.state, call, self.now)
        if refused:
            return 'refused', refused
        said = Answer(answer, failed, **limit)
        self.state, note, refused = guard.settle(self.state, call, said, self.now)
        return ('refused', refused) if refused else ('ran', note)


class LoopTests(unittest.TestCase):
    def test_the_third_same_answer_is_noted_and_the_fifth_refused(self):
        t = Turn()
        got = [t.run() for _ in range(5)]
        self.assertEqual([g[1] for g in got[:2]], ['', ''])
        self.assertEqual(got[2], ('ran', guard.LOOP_NOTE))
        self.assertEqual(got[3], ('ran', guard.LOOP_NOTE))
        self.assertEqual(got[4][0], 'refused')
        self.assertIn('same answer each time', got[4][1])
        self.assertEqual(t.run(Call('Sentry', 'search_issues', {'query': 'other'}))[0], 'ran')

    def test_args_differing_only_in_order_and_spaces_are_one_call(self):
        a = Call('S', 't', {'q': 'a  b', 'n': 1})
        b = Call('S', 't', {'n': 1, 'q': ' a b '})
        self.assertEqual(a.key, b.key)

    def test_polling_with_changing_answers_is_never_a_loop(self):
        t = Turn()
        for i in range(40):
            self.assertEqual(t.run(answer=f'status {i % 2}'), ('ran', ''))

    def test_only_the_last_calls_are_remembered(self):
        t = Turn()
        for i in range(guard.REMEMBERED + 10):
            t.run(Call('S', f't{i}', {'i': i}), failed=True)
        self.assertEqual(len(t.state['seen']), guard.REMEMBERED)
        self.assertEqual(len(t.state['streaks']), guard.REMEMBERED)


class StreakTests(unittest.TestCase):
    def test_the_same_error_three_times_in_a_row_refuses_the_tool(self):
        t = Turn()
        self.assertEqual(t.run(answer='bad id', failed=True)[0], 'ran')
        self.assertEqual(
            t.run(Call('Sentry', 'search_issues', {'query': 'fixed'}), 'bad id', True)[0], 'ran'
        )
        self.assertEqual(
            t.run(Call('Sentry', 'search_issues', {'query': 'x'}), 'bad id', True)[0], 'ran'
        )
        got = t.run(Call('Sentry', 'search_issues', {'query': 'y'}))
        self.assertEqual(got, ('refused', guard.STREAK.format(tool='search_issues', n=3)))

    def test_a_fix_between_failures_resets_the_streak(self):
        t = Turn()
        for answer, failed in (('bad', True), ('bad', True), ('ok', False), ('bad', True)):
            t.run(Call('S', 't', {'a': answer + str(failed)}), answer, failed)
        self.assertEqual(t.run(Call('S', 't', {'a': 'z'}))[0], 'ran')


class RateLimitTests(unittest.TestCase):
    def test_retry_after_is_waited_out(self):
        t = Turn(step=timedelta(seconds=1))
        got = t.run(answer='Sentry answered HTTP 429', failed=True, limited=True, retry_after=7)
        self.assertEqual(got, ('refused', 'Sentry is limiting requests; try again in 7 s.'))
        self.assertEqual(t.run(), ('refused', 'Sentry is limiting requests; try again in 6 s.'))
        self.assertEqual(t.run(Call('Linear', 'x', {}))[0], 'ran', 'another source is not held')
        t.now += timedelta(seconds=6)
        self.assertEqual(t.run()[0], 'ran')

    def test_without_retry_after_the_backoff_doubles_to_its_cap(self):
        t = Turn(step=timedelta(seconds=0))
        waits = []
        with mock.patch.object(guard.random, 'uniform', lambda lo, hi: hi):
            for _ in range(8):
                _, said = t.run(answer='Sentry answered HTTP 429', failed=True, limited=True)
                waits.append(int(re.search(r'again in (\d+) s', said).group(1)))
                t.now += timedelta(seconds=waits[-1])
        self.assertEqual(waits, [1, 2, 4, 8, 16, 32, 32, 32])

    def test_the_jitter_stays_within_half_to_whole(self):
        t = Turn(step=timedelta(seconds=0))
        t.state = {'backoff': {'Sentry': {'until': T0.isoformat(), 'step': 5}}}
        with mock.patch.object(guard.random, 'uniform', lambda lo, hi: lo):
            self.assertIn('try again in 16 s', t.run(failed=True, limited=True)[1])


class BucketTests(unittest.TestCase):
    def test_a_burst_of_sixty_then_one_every_five_seconds(self):
        t = Turn(step=timedelta(0))
        got = [t.run(Call('S', 't', {'i': i}))[0] for i in range(guard.BUCKET + 1)]
        self.assertEqual(got.count('ran'), guard.BUCKET)
        self.assertEqual(
            t.run(Call('S', 't', {'i': -1})), ('refused', guard.BUCKET_EMPTY.format(wait=5))
        )
        t.now += timedelta(seconds=guard.REFILL_S)
        self.assertEqual(t.run(Call('S', 't', {'i': -2}))[0], 'ran')

    def test_a_turn_running_for_hours_at_a_steady_pace_keeps_going(self):
        t = Turn(step=timedelta(seconds=guard.REFILL_S))
        for i in range(1000):  # 83 minutes of calls
            self.assertEqual(t.run(Call('S', 't', {'i': i}), answer=str(i))[0], 'ran')

    def test_the_backstop(self):
        t = Turn()
        t.state = {'calls': guard.BACKSTOP}
        self.assertEqual(t.run(), ('refused', guard.BACKSTOP_HIT))

    def test_every_call_is_counted_in_the_state(self):
        t = Turn()
        for i in range(3):
            t.run(Call('S', 't', {'i': i}))
        self.assertEqual(t.state['calls'], 3)


class ToolsTests(unittest.TestCase):
    def test_a_sources_tools_are_kept_by_source(self):
        state = guard.with_tools({}, 'Sentry', False, {'search': ['sentry__search', 'read']})
        state = guard.with_tools(state, 'Linear', True, {'tag': ['linear__tag', 'change']})
        self.assertEqual(
            guard.tools_of(state, 'Sentry', False), {'search': ['sentry__search', 'read']}
        )
        self.assertIsNone(guard.tools_of(state, 'Other', False))

    def test_they_are_kept_for_the_access_they_were_listed_at(self):
        state = guard.with_tools({}, 'Sentry', False, {'fix': ['sentry__fix', 'held']})
        self.assertIsNone(guard.tools_of(state, 'Sentry', True))


if __name__ == '__main__':
    unittest.main()
