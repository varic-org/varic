"""The hedge decision, as the pure functions it is built from.

No sessions, no threads, no registry: whether a duplicate request is allowed at
all (auth_mode dominates the flag, so cloud/API-key mode can never reach it),
how the trigger knob is hardened against a typo that would silently disable
hedging, that the hedge lane is a distinct registry key, and the single-claim
arbitration itself.

Run from the repo root:
    PYTHONPATH=services .venv/bin/python -m unittest llm_core.harnesses.claude.tests.test_agent_sdk_warm_gate -v
"""

import os
import unittest

from llm_core import agent_sdk
from llm_core.harnesses.claude.agent_sdk import TurnResult


class HedgeGateTest(unittest.TestCase):
    """The T-201 guard, tested as the pure function it is: auth_mode dominates the
    flag, so cloud/API-key mode can never reach the duplicate request."""

    def setUp(self):
        self._saved = os.environ.get('VARIC_HEDGE')
        self.addCleanup(self._restore)

    def _restore(self):
        if self._saved is None:
            os.environ.pop('VARIC_HEDGE', None)
        else:
            os.environ['VARIC_HEDGE'] = self._saved

    def test_subscription_hedges_by_default_api_key_never_does(self):
        for flag, subscription, api_key in (
            (None, True, False),  # default: on for subscription only
            ('on', True, False),
            ('1', True, False),
            ('off', False, False),
            ('OFF', False, False),
            ('0', False, False),
            ('false', False, False),
            ('no', False, False),
        ):
            with self.subTest(flag=flag):
                if flag is None:
                    os.environ.pop('VARIC_HEDGE', None)
                else:
                    os.environ['VARIC_HEDGE'] = flag
                self.assertIs(agent_sdk._hedge_enabled('subscription'), subscription)
                self.assertIs(agent_sdk._hedge_enabled('api_key'), api_key)
                # Anything that isn't literally 'subscription' is un-hedgeable.
                self.assertIs(agent_sdk._hedge_enabled(''), False)
                self.assertIs(agent_sdk._hedge_enabled(None), False)

    def test_trigger_knob_is_hardened(self):
        saved = os.environ.get('VARIC_HEDGE_TRIGGER_S')
        self.addCleanup(
            lambda: (
                os.environ.pop('VARIC_HEDGE_TRIGGER_S', None)
                if saved is None
                else os.environ.__setitem__('VARIC_HEDGE_TRIGGER_S', saved)
            )
        )
        os.environ.pop('VARIC_HEDGE_TRIGGER_S', None)
        self.assertEqual(agent_sdk._hedge_trigger_s(), 15.0)
        os.environ['VARIC_HEDGE_TRIGGER_S'] = 'soon'
        self.assertEqual(agent_sdk._hedge_trigger_s(), 15.0)  # garbage → default
        os.environ['VARIC_HEDGE_TRIGGER_S'] = '-4'
        self.assertEqual(agent_sdk._hedge_trigger_s(), 0.01)  # sub-floor → floor
        os.environ['VARIC_HEDGE_TRIGGER_S'] = '2.5'
        self.assertEqual(agent_sdk._hedge_trigger_s(), 2.5)
        # float() happily parses these and they slip every ordinary comparison
        # (nan < floor is False, inf < floor is False). A NaN timeout makes
        # Condition.wait_for() wait out its predicate forever, so a typo'd export
        # would SILENTLY disable hedging instead of falling back to the default.
        os.environ['VARIC_HEDGE_TRIGGER_S'] = 'nan'
        self.assertEqual(agent_sdk._hedge_trigger_s(), 15.0)
        os.environ['VARIC_HEDGE_TRIGGER_S'] = 'inf'
        self.assertEqual(agent_sdk._hedge_trigger_s(), 15.0)

    def test_hedge_lane_is_a_distinct_registry_key(self):
        key = ('m', 'sys-hash', 'tok')
        self.assertNotEqual(agent_sdk._hedge_key(key), key)
        self.assertEqual(agent_sdk._hedge_key(key)[:3], key)
        # Two different primaries never collide in the hedge lane.
        self.assertNotEqual(
            agent_sdk._hedge_key(key), agent_sdk._hedge_key(('m2', 'sys-hash', 'tok'))
        )


class _ProgressSession:
    """Minimal session stand-in for the race primitives: reports one progress
    event, then returns."""

    def __init__(self, text):
        self.text = text

    def run(self, prompt, attachments, model, on_progress):
        on_progress(0.5, len(self.text))
        return TurnResult(self.text, None, None)


class HedgeRacePrimitiveTest(unittest.TestCase):
    """The arbitration itself, without sessions or threads."""

    def test_claim_is_single_assignment(self):
        race = agent_sdk._HedgeRace()
        a = agent_sdk._RaceSide('primary', ('k',))
        b = agent_sdk._RaceSide('hedge', ('k', 'hedge'))
        self.assertTrue(race.claim(a))
        self.assertTrue(race.claim(a))  # the winner may re-claim (its own tokens)
        self.assertFalse(race.claim(b))
        self.assertIs(race.winner, a)

    def test_only_the_winner_forwards_progress(self):
        # One coherent stream for the user: the loser's output never reaches the
        # caller's heartbeat, even when it keeps producing after losing.
        race = agent_sdk._HedgeRace()
        seen = []
        a = agent_sdk._RaceSide('primary', ('k',), _ProgressSession('winner-text'))
        b = agent_sdk._RaceSide('hedge', ('k', 'hedge'), _ProgressSession('loser'))
        agent_sdk._race_side_body(a, race, 'p', None, 'm', lambda e, c: seen.append(c))
        agent_sdk._race_side_body(b, race, 'p', None, 'm', lambda e, c: seen.append(c))
        self.assertEqual(seen, [len('winner-text')])
        self.assertIs(race.winner, a)
        self.assertTrue(a.done.is_set() and b.done.is_set())
        self.assertEqual(a.result.text, 'winner-text')


if __name__ == '__main__':
    unittest.main()
