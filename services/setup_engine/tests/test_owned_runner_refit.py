"""A setup turn on a model whose window Varic did not know (an OpenRouter model) never sends
the whole pile of output until the gateway refuses it: it trims to the window the gateway's
listing gives, and when the gateway still refuses for length it trims to the window the
refusal names and tries again.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_owned_runner_refit -v
"""

from __future__ import annotations

import tempfile
import unittest
from unittest import mock

from llm_core import budget
from llm_core.providers import vendor_tools
from llm_core.providers.base import VendorRefused
from setup_engine.llm import PlannerUnavailable
from setup_engine.owned_runner import REFITS, TRIMMED, OwnedRunner, refit
from setup_engine.tests.test_owned_runner import SERVER, _round, _Shell

SAID = (
    "This endpoint's maximum context length is 1048576 tokens. However, you requested about "
    '3197227 tokens (3165227 of text input, 32000 in the output). Please reduce the length of '
    'the input, or use the context-compression plugin to compress your prompt automatically.'
)


def _overflow(window=1048576):
    return VendorRefused('openrouter', SAID.replace('1048576', str(window)))


class _Loud(_Shell):
    """A shell whose every command prints a lot."""

    def call(self, name, args):
        self.calls.append((name, args))
        return 'x' * 40_000, False


def _run(i):
    return _round('', [{'id': f'c{i}', 'name': 'run', 'input': {'argv': ['make', f's{i}']}}])


class RefitTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()

    def _turn(self, rounds, window=None):
        seen = []

        def tool_round(provider, model, key, messages, tools, **kw):
            seen.append([dict(m, content=_copy(m['content'])) for m in messages])
            nxt = rounds.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return nxt

        with mock.patch.object(vendor_tools, 'tool_round', side_effect=tool_round):
            result = OwnedRunner(provider='openrouter', key='sk-or-zz', window=window).run_turn(
                'Set up the project.',
                'SYSTEM',
                'openrouter/zz-vendor/zz-model',
                self.root,
                60,
                'no more reads',
                sources=_Loud(),
            )
        return result, seen

    def test_the_window_a_refusal_names_is_read(self):
        self.assertEqual(budget.said_window(_overflow()), 1048576)
        self.assertIsNone(budget.said_window(VendorRefused('openrouter', 'rate limited')))

    def test_a_refusal_for_length_trims_to_the_window_it_names_and_tries_again(self):
        rounds = [_run(i) for i in range(4)] + [_overflow(window=30_000), _round('It runs.')]
        result, seen = self._turn(rounds)
        self.assertEqual(result.text, 'It runs.')
        refused, retried = seen[-2], seen[-1]
        self.assertEqual(_trimmed(refused), 0)
        self.assertGreater(_trimmed(retried), 0)
        self.assertLess(budget.estimate('SYSTEM', retried), 30_000)

    def test_a_listed_window_trims_before_the_gateway_has_to_refuse(self):
        rounds = [_run(i) for i in range(4)] + [_round('It runs.')]
        result, seen = self._turn(rounds, window=30_000)
        self.assertEqual(result.text, 'It runs.')
        self.assertGreater(_trimmed(seen[-1]), 0)

    def test_another_refusal_is_not_retried(self):
        with self.assertRaises(PlannerUnavailable):
            self._turn([VendorRefused('openrouter', 'Your key was rejected (401).')])

    def test_it_re_fits_a_few_times_then_says_so(self):
        self.assertEqual(refit(_overflow(), None, 0), 1048576)
        self.assertEqual(refit(_overflow(), 2_000_000, 0), 1048576)  # the server's word wins
        self.assertEqual(refit(_overflow(), 1048576, 1), 786432)  # denser than chars/4: lower
        self.assertIsNone(refit(_overflow(), 1048576, REFITS))
        with self.assertRaises(PlannerUnavailable):
            self._turn([_run(0)] + [_overflow(window=30_000)] * (REFITS + 1))


class WhatOneRoundAsksToWrite(unittest.TestCase):
    """OpenRouter reserves credit for the whole `max_tokens` before it answers."""

    def _asked(self, runner, model):
        asked = []

        def tool_round(*_a, max_tokens, **_k):
            asked.append(max_tokens)
            return _round('It runs.')

        with mock.patch.object(vendor_tools, 'tool_round', side_effect=tool_round):
            runner.run_turn('Go.', 'S', model, tempfile.mkdtemp(), 60, 'cap', sources=_Shell())
        return asked

    def test_a_hosted_vendor_is_asked_for_16k(self):
        for window, want in ((None, 16_000), (1_000_000, 16_000), (9_000, None)):
            with self.subTest(window=window):
                runner = OwnedRunner(provider='openrouter', key='sk-or-zz', window=window)
                (asked,) = self._asked(runner, 'openrouter/zz-vendor/zz-model')
                if want:
                    self.assertEqual(asked, want)
                else:
                    self.assertLess(asked, 9_000)  # the window still wins

    def test_a_users_own_server_keeps_the_full_ceiling(self):
        self.assertEqual(self._asked(OwnedRunner(SERVER), 'endpoint/zz'), [budget.CEILING])


def _copy(content):
    return [dict(b) for b in content] if isinstance(content, list) else content


def _trimmed(messages):
    return sum(
        1
        for m in messages
        if isinstance(m['content'], list)
        for b in m['content']
        if b.get('type') == 'tool_result' and b.get('content') == TRIMMED
    )


if __name__ == '__main__':
    unittest.main()
