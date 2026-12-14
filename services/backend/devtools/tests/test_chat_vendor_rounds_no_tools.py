"""A NO-TOOLS TURN THAT ANSWERS WITH A TOOL CALL ANYWAY.

Measured 2026-10-17: a model told it has no tools wrote `{"path": "calc.py"}` and, in Plan
mode, an empty `<tool_code> </tool_code>`; the loop returned each verbatim and the person
read it as the answer. `run_rounds` now recognises a tool call in words on a turn that
offered none, nudges once (the assistant's text and the nudge join the transcript, so the
next round sees what it did), and after a second one says the plain sentence instead.

A turn WITH tools is untouched: a bare JSON object there is just an answer, and the loop
reads `tool_calls`, never the text.

Run: bash infra/scripts/backend_tests.sh devtools.tests.test_chat_vendor_rounds_no_tools
"""

import json
from unittest.mock import patch

from django.test import SimpleTestCase

from llm_core.providers.base import RoundResult

from .. import chat_vendor_rounds


class LooksLikeToolCallTextTestCase(SimpleTestCase):
    def test_a_bare_json_object_is_a_call_in_words(self):
        self.assertTrue(chat_vendor_rounds.looks_like_tool_call_text('{"path": "calc.py"}'))
        self.assertTrue(
            chat_vendor_rounds.looks_like_tool_call_text('  {\n  "path": "calc.py"\n}\n')
        )

    def test_a_fenced_json_object_is_too(self):
        self.assertTrue(
            chat_vendor_rounds.looks_like_tool_call_text('```json\n{"path": "calc.py"}\n```')
        )
        # Measured in Plan mode: the fence carried a made-up info string.
        self.assertTrue(
            chat_vendor_rounds.looks_like_tool_call_text(
                '\n\n```varic-tools\n{"command": "find", "args": {"path": "."}}\n```'
            )
        )

    def test_a_tool_tag_is_whatever_it_wraps(self):
        self.assertTrue(chat_vendor_rounds.looks_like_tool_call_text('<tool_code> </tool_code>'))
        self.assertTrue(
            chat_vendor_rounds.looks_like_tool_call_text(
                '<tool_call>{"name": "read_file"}</tool_call>'
            )
        )
        self.assertTrue(
            chat_vendor_rounds.looks_like_tool_call_text('<function_call name="grep_code">')
        )

    def test_the_prompted_protocol_s_own_envelope_is_not_a_stray_call(self):
        """`{"call": …}` is what `llm_core/sources/prompted.py` asks a no-tools server for;
        its reader dispatches it, and this loop must not nudge it away first."""
        self.assertFalse(
            chat_vendor_rounds.looks_like_tool_call_text('{"call": "sources", "args": {}}')
        )
        self.assertFalse(
            chat_vendor_rounds.looks_like_tool_call_text(
                '```json\n{"call": "source_tools", "args": {"source": "x"}}\n```'
            )
        )

    def test_prose_is_not_even_when_it_quotes_json(self):
        self.assertFalse(
            chat_vendor_rounds.looks_like_tool_call_text('I cannot read calc.py in this turn.')
        )
        self.assertFalse(
            chat_vendor_rounds.looks_like_tool_call_text(
                'The config is `{"debug": true}` by default.'
            )
        )
        self.assertFalse(
            chat_vendor_rounds.looks_like_tool_call_text('{"a": 1} and then some prose')
        )
        self.assertFalse(chat_vendor_rounds.looks_like_tool_call_text('[1, 2, 3]'))
        self.assertFalse(chat_vendor_rounds.looks_like_tool_call_text(''))
        self.assertFalse(chat_vendor_rounds.looks_like_tool_call_text(None))


class _Reader:
    offline = False
    box_name = 'box'

    def prefetch(self, calls):
        pass


def _round(text):
    return RoundResult(text, [], 'stop', 'm', input_tokens=10, output_tokens=5)


def _run(rounds, tools):
    """Drive `run_rounds` to its return; `(frames, final_text, said_rounds)`."""
    messages = [{'role': 'user', 'content': [{'type': 'text', 'text': 'what does greet() do?'}]}]
    frames = []
    with (
        patch.object(chat_vendor_rounds.vendor_tools, 'tool_round', side_effect=rounds) as asked,
        patch.object(chat_vendor_rounds, 'applies_effort', return_value=True),
    ):
        gen = chat_vendor_rounds.run_rounds(
            'openai', 'gpt-x', 'k', messages, system='s', reader=_Reader(), tools=tools, window=None
        )
        try:
            while True:
                frames.append(next(gen))
        except StopIteration as done:
            final_text, _tin, _tout, _cost = done.value
    deltas = ''.join(json.loads(f[6:])['delta'] for f in frames if '"delta"' in f)
    return deltas, final_text, asked.call_args_list, messages


class NoToolsNudgeTestCase(SimpleTestCase):
    def test_one_tool_call_in_words_is_nudged_and_the_prose_round_wins(self):
        deltas, final, calls, messages = _run(
            [_round('{"path": "calc.py"}'), _round('greet() most likely returns a greeting.')],
            tools=[],
        )
        self.assertEqual(final, 'greet() most likely returns a greeting.')
        self.assertEqual(deltas, final)
        self.assertEqual(len(calls), 2)
        # The second round saw what the model wrote and the nudge, in that order.
        self.assertEqual(messages[-2]['role'], 'assistant')
        self.assertEqual(messages[-2]['content'][0]['text'], '{"path": "calc.py"}')
        self.assertEqual(messages[-1]['role'], 'user')
        self.assertEqual(messages[-1]['content'][0]['text'], chat_vendor_rounds.NUDGE_NO_TOOLS)

    def test_a_second_tool_call_in_words_becomes_the_plain_sentence(self):
        deltas, final, calls, _messages = _run(
            [_round('{"path": "calc.py"}'), _round('<tool_code> </tool_code>')], tools=[]
        )
        self.assertEqual(final, chat_vendor_rounds.NO_TOOLS_FALLBACK)
        self.assertEqual(deltas, final)
        self.assertEqual(len(calls), 2)

    def test_a_prose_answer_on_a_no_tools_turn_is_returned_as_is(self):
        _deltas, final, calls, _messages = _run([_round('It greets the caller by name.')], tools=[])
        self.assertEqual(final, 'It greets the caller by name.')
        self.assertEqual(len(calls), 1)

    def test_a_turn_with_tools_never_reads_the_text_for_a_call(self):
        """With tools offered, a bare JSON answer is an answer: `tool_calls` is the only
        thing the loop reads (D1), and nothing is nudged."""
        tools = [{'name': 'read_file', 'description': 'd', 'input_schema': {'type': 'object'}}]
        _deltas, final, calls, _messages = _run([_round('{"path": "calc.py"}')], tools=tools)
        self.assertEqual(final, '{"path": "calc.py"}')
        self.assertEqual(len(calls), 1)
