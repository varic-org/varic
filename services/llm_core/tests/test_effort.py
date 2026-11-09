"""Effort per surface, rendered from the catalog ladder (docs/private/ENDPOINT_PLAN.md §3b).

Run: cd services && python3 -m unittest llm_core.tests.test_effort -v
"""

import json
import unittest

import httpx

from llm_core import effort
from llm_core import vendor_complete as vc
from llm_core import vendor_tools as vt
from llm_core.catalog import model_catalog_gen as catalog

TOOLS = [{'name': 'read_file', 'description': 'Read.', 'input_schema': {'type': 'object'}}]


def _row(**want):
    """A catalog row matching every `want` predicate, or skip — the suite reads the real
    catalog rather than inventing ids the wire would never see."""
    for m in catalog.MODEL_CATALOG:
        if all(fn(m) for fn in want.values()):
            return m['id']
    raise unittest.SkipTest(f'no catalog row matches {list(want)}')


TOGGLE = _row(a=lambda m: 'thinking-toggle' in (m.get('capabilities') or []))
ALWAYS = _row(a=lambda m: 'thinking-always' in (m.get('capabilities') or []))
NO_LADDER = _row(a=lambda m: m.get('provider') == 'anthropic' and not m.get('reasoning_levels'))
GPT = _row(a=lambda m: m.get('provider') == 'openai' and m.get('reasoning_levels'))


class PerSurface(unittest.TestCase):
    def test_the_surfaces_that_deliberate_nothing_run_low_and_chat_carries_nothing(self):
        self.assertEqual(effort.for_surface('extract', TOGGLE), 'low')
        self.assertEqual(effort.for_surface('agent', TOGGLE), 'low')
        self.assertEqual(effort.for_surface('chat', TOGGLE), '')

    def test_classify_runs_at_the_bottom_of_the_models_ladder(self):
        self.assertEqual(effort.for_surface('classify', GPT), 'none')
        self.assertEqual(effort.for_surface('classify', TOGGLE), 'low')
        self.assertEqual(effort.for_surface('classify', NO_LADDER), '')
        self.assertEqual(effort.for_surface('classify', 'endpoint/qwen3:8b'), 'none')

    def test_a_level_the_model_does_not_take_is_not_sent(self):
        self.assertEqual(effort.for_model(NO_LADDER, 'low'), '')
        self.assertEqual(effort.for_model(TOGGLE, 'not-a-level'), '')
        self.assertEqual(effort.for_model(TOGGLE, ''), '')
        # A connected server's model has no catalog row: the intent passes through, and the
        # endpoint module renders only what the connect found the server accepts.
        self.assertEqual(effort.for_model('endpoint/qwen3:8b', 'low'), 'low')


def _capture(reply):
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=reply)

    return seen, httpx.MockTransport(handler)


_ANT = {
    'content': [{'type': 'text', 'text': 'ok'}],
    'stop_reason': 'end_turn',
    'usage': {'input_tokens': 1, 'output_tokens': 1},
}
_OAI = {
    'choices': [{'message': {'role': 'assistant', 'content': 'ok'}, 'finish_reason': 'stop'}],
    'usage': {'prompt_tokens': 1, 'completion_tokens': 1},
}


class OnTheClaudeWire(unittest.TestCase):
    """DATA-DRIVEN off the catalog row, never a version parse: a toggle row takes adaptive
    thinking + effort; an always-on row (Fable) takes effort alone — an explicit thinking
    config is a 400 there; a row with no ladder (Haiku 4.5) takes nothing. `budget_tokens`
    is deprecated on 4.6 and a 400 on 4.7+, so it is never sent (D10)."""

    def test_a_toggle_row_gets_adaptive_thinking_and_the_effort(self):
        seen, transport = _capture(_ANT)
        vc.complete('anthropic', TOGGLE, 'k', 'hi', transport=transport, effort='low')
        self.assertEqual(seen[0]['thinking'], {'type': 'adaptive'})
        self.assertEqual(seen[0]['output_config'], {'effort': 'low'})
        self.assertNotIn('budget_tokens', json.dumps(seen[0]))

    def test_an_always_on_row_gets_the_effort_and_no_thinking_key(self):
        seen, transport = _capture(_ANT)
        vt.tool_round(
            'anthropic',
            ALWAYS,
            'k',
            [{'role': 'user', 'content': 'hi'}],
            TOOLS,
            transport=transport,
            effort='low',
        )
        self.assertNotIn('thinking', seen[0])
        self.assertEqual(seen[0]['output_config'], {'effort': 'low'})

    def test_a_row_with_no_ladder_gets_nothing(self):
        seen, transport = _capture(_ANT)
        vc.complete('anthropic', NO_LADDER, 'k', 'hi', transport=transport, effort='low')
        self.assertNotIn('thinking', seen[0])
        self.assertNotIn('output_config', seen[0])

    def test_no_effort_is_the_byte_identical_request_of_before(self):
        seen, transport = _capture(_ANT)
        vc.complete('anthropic', TOGGLE, 'k', 'hi', transport=transport)
        self.assertNotIn('thinking', seen[0])
        self.assertNotIn('output_config', seen[0])

    def test_a_connected_server_gets_only_the_switch_that_turns_thinking_off(self):
        seen, transport = _capture(_ANT)
        vc.complete(
            'endpoint',
            'endpoint/qwen3:8b',
            'k',
            'hi',
            transport=transport,
            base_url='http://127.0.0.1:8080',
            effort='low',
        )
        self.assertEqual(seen[0]['thinking'], {'type': 'disabled'})
        self.assertNotIn('output_config', seen[0])


class OnTheOpenAIWire(unittest.TestCase):
    def test_a_tool_free_completion_carries_the_effort(self):
        seen, transport = _capture(_OAI)
        vc.complete('openai', GPT, 'k', 'hi', transport=transport, effort='low')
        self.assertEqual(seen[0]['reasoning_effort'], 'low')

    def test_no_effort_sends_no_reasoning_key_on_a_completion(self):
        seen, transport = _capture(_OAI)
        vc.complete('openai', GPT, 'k', 'hi', transport=transport)
        self.assertNotIn('reasoning_effort', seen[0])

    def test_a_tool_round_stays_reasoning_off_because_the_wire_refuses_otherwise(self):
        """Re-measured 2026-09-18 on gpt-5.6-luna: `reasoning_effort: low` + function tools
        on /v1/chat/completions → 400 "Function tools with reasoning_effort are not
        supported … use /v1/responses or set reasoning_effort to 'none'". The `none` is a
        decision with a cause, not a default nobody chose — the ledger's D9 was corrected."""
        seen, transport = _capture(_OAI)
        vt.tool_round(
            'openai',
            GPT,
            'k',
            [{'role': 'user', 'content': 'hi'}],
            TOOLS,
            transport=transport,
            effort='low',
        )
        self.assertEqual(seen[0]['reasoning_effort'], 'none')


if __name__ == '__main__':
    unittest.main()
