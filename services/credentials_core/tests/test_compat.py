"""The compatibility record — what a connect measures per model, and what it never does.

Run from services/:
    python -m unittest credentials_core.tests.test_compat -v

Hermetic like its siblings: `httpx.Client` is patched to drive real httpx through a
`MockTransport`, so the routes, the bodies and the clock are all exercised. What it cannot
prove (docs/BUILDING_SMART_FEATURES.md R1) is that a real Ollama/llama.cpp/vLLM answers
these shapes today — the Phase 3 runs recorded in docs/private/ENDPOINT_DEFECT_LEDGER.md are that.
"""

import json
import time
import unittest

import httpx

from llm_core import budget

from .. import bounded, compat, serverprobe
from .test_endpoint_connect import LOCAL_URL, _serving

MODEL = 'qwen3:8b'
FAR = 60  # seconds of clock — "plenty" for every case that is not about the clock


def _messages_reply(request, *, tools_reply=True, needs_reply=None):
    if b'"tools"' in request.content:
        if tools_reply:
            return httpx.Response(
                200,
                json={
                    'content': [{'type': 'tool_use', 'id': 't1', 'name': 'ping', 'input': {}}],
                    'stop_reason': 'tool_use',
                },
            )
        return httpx.Response(200, json={'content': [{'type': 'text', 'text': '{"name":..}'}]})
    return needs_reply or httpx.Response(
        200,
        json={
            'content': [{'type': 'text', 'text': 'A unit test checks one piece of code.'}],
            'stop_reason': 'end_turn',
            'usage': {'input_tokens': 30, 'output_tokens': 61},
        },
    )


def _server(*, window_route=None, tools_reply=True, needs_reply=None, seen=None):
    """A server answering `/v1/messages` and, optionally, ONE window route."""

    def handler(request):
        if seen is not None:
            seen.append(request)
        path = request.url.path
        if path.endswith('/v1/messages'):
            return _messages_reply(request, tools_reply=tools_reply, needs_reply=needs_reply)
        if window_route and path.endswith(window_route[0]):
            return httpx.Response(200, json=window_route[1])
        return httpx.Response(404)

    return handler


def _measure(handler, models=(MODEL,), until=None, listing=None):
    with _serving(handler):
        return compat.measure(LOCAL_URL, {}, list(models), until or bounded.deadline(FAR), listing)


class TheFourQuestions(unittest.TestCase):
    def test_a_well_behaved_model_on_a_known_window_fits(self):
        ps = {'models': [{'name': MODEL, 'model': MODEL, 'context_length': 8192}]}
        record = _measure(_server(window_route=('/api/ps', ps)))
        entry = record['models'][MODEL]
        self.assertEqual(entry['tools'], serverprobe.TOOLS)
        self.assertEqual((entry['window'], entry['window_source']), (8192, 'api/ps'))
        self.assertEqual((entry['needs'], entry['needs_tokens']), (compat.FITS, 61))
        self.assertEqual(entry['verdict'], budget.FIT_OK)
        self.assertEqual(entry['accepts'], [])
        self.assertIn('measured_at', record)

    def test_ollama_is_asked_for_its_window_after_the_model_is_loaded(self):
        """`/api/ps` lists LOADED models only — empty cold (checked 2026-09-18). The tool
        question loads the model; the window question must come after it."""
        order = []

        def handler(request):
            order.append(request.url.path)
            if request.url.path.endswith('/v1/messages'):
                return _messages_reply(request)
            if request.url.path.endswith('/api/ps'):
                return httpx.Response(
                    200, json={'models': [{'name': MODEL, 'context_length': 4096}]}
                )
            return httpx.Response(404)

        record = _measure(handler)
        self.assertEqual(record['models'][MODEL]['window'], 4096)
        first_messages = order.index('/v1/messages')
        self.assertLess(first_messages, order.index('/api/ps'))

    def test_the_verbose_thinker_on_a_small_window_is_exceeded_and_tight_never_lies(self):
        """qwen3:8b at 4,096: the bounded question comes back `max_tokens` with nothing
        written (plan §8.4's shape). That is a FINDING, never null."""
        spent = httpx.Response(
            200,
            json={
                'content': [{'type': 'thinking', 'thinking': '...'}],
                'stop_reason': 'max_tokens',
                'usage': {'input_tokens': 30, 'output_tokens': 1500},
            },
        )
        ps = {'models': [{'name': MODEL, 'context_length': 4096}]}
        record = _measure(_server(window_route=('/api/ps', ps), needs_reply=spent))
        entry = record['models'][MODEL]
        self.assertEqual(entry['needs'], compat.EXCEEDED)
        self.assertIsNone(entry['needs_tokens'])
        self.assertEqual(entry['verdict'], compat.EXCEEDED)

    def test_a_finished_answer_that_leaves_too_little_room_is_tight(self):
        """It finished in 3,600, but 8,192 − 512 leaves 7,680, less than 3,600 + the
        4,096 answer floor: the connect-time warning (`budget.too_small`), computed here once."""
        big = httpx.Response(
            200,
            json={
                'content': [{'type': 'text', 'text': 'ok'}],
                'stop_reason': 'end_turn',
                'usage': {'input_tokens': 30, 'output_tokens': 3600},
            },
        )
        ps = {'models': [{'name': MODEL, 'context_length': 8192}]}
        record = _measure(_server(window_route=('/api/ps', ps), needs_reply=big))
        self.assertEqual(record['models'][MODEL]['verdict'], budget.FIT_TIGHT)

    def test_the_needs_question_is_bounded_by_the_room_the_window_leaves(self):
        """Never more than `NEEDS_PROBE_TOKENS`, and never more than the window can hold
        (D24: vLLM 400s on prompt + max_tokens > window)."""
        sent = []

        def handler(request):
            if request.url.path.endswith('/v1/messages') and b'"tools"' not in request.content:
                sent.append(json.loads(request.content)['max_tokens'])
            if request.url.path.endswith('/api/ps'):
                return httpx.Response(
                    200, json={'models': [{'name': MODEL, 'context_length': 1200}]}
                )
            return _server()(request)

        _measure(handler)
        self.assertEqual(len(sent), 1)
        self.assertLess(sent[0], 1200)
        self.assertLessEqual(sent[0], budget.NEEDS_PROBE_TOKENS)

    def test_no_window_means_the_bounded_amount_and_no_verdict_about_the_window(self):
        record = _measure(_server())
        entry = record['models'][MODEL]
        self.assertIsNone(entry['window'])
        self.assertIsNone(entry['window_source'])
        self.assertEqual(entry['needs'], compat.FITS)
        self.assertEqual(entry['verdict'], budget.FIT_OK)


class WhereTheWindowLives(unittest.TestCase):
    def test_llamacpp_props_gives_the_window_and_what_it_accepts_for_free(self):
        props = {
            'default_generation_settings': {'n_ctx': 16384},
            'chat_template_caps': {
                'supports_tools': True,
                'supports_system_role': True,
                'x': False,
            },
        }
        record = _measure(_server(window_route=('/props', props)))
        entry = record['models'][MODEL]
        self.assertEqual((entry['window'], entry['window_source']), (16384, 'props'))
        self.assertEqual(entry['accepts'], ['supports_system_role', 'supports_tools'])

    def test_vllm_reads_the_listing_the_probe_already_fetched_and_dials_it_no_second_time(self):
        seen = []
        listing = {'data': [{'id': MODEL, 'max_model_len': 128000}]}
        record = _measure(_server(seen=seen), listing=listing)
        entry = record['models'][MODEL]
        self.assertEqual((entry['window'], entry['window_source']), (128000, 'models'))
        self.assertEqual([r.url.path for r in seen if r.url.path.endswith('/v1/models')], [])

    def test_lm_studio_gives_the_loaded_window_never_the_trained_one(self):
        rows = {'data': [{'id': MODEL, 'loaded_context_length': 4096, 'max_context_length': 32768}]}
        record = _measure(_server(window_route=('/api/v0/models', rows)))
        self.assertEqual(record['models'][MODEL]['window'], 4096)

    def test_a_refusal_that_names_the_ceiling_teaches_the_window(self):
        refusal = httpx.Response(
            400,
            json={
                'error': {
                    'message': "This model's maximum context length is 128000 tokens. "
                    'However, you requested 65535 output tokens'
                }
            },
        )
        record = _measure(_server(needs_reply=refusal))
        entry = record['models'][MODEL]
        self.assertEqual((entry['window'], entry['window_source']), (128000, 'refusal'))
        self.assertIsNone(entry['needs'])


class TheClockAndTheUnknown(unittest.TestCase):
    def test_a_spent_clock_measures_nobody_and_dials_nobody(self):
        def never(request):
            raise AssertionError(f'dialled {request.url} with no budget left')

        record = _measure(never, until=time.monotonic() - 1)
        self.assertEqual(record['models'], {})

    def test_models_are_measured_in_order_until_the_clock_runs_out(self):
        def slow(request):
            time.sleep(0.03)
            return _server()(request)

        record = _measure(slow, models=('a', 'b', 'c', 'd', 'e', 'f'), until=time.monotonic() + 0.1)
        measured = list(record['models'])
        self.assertTrue(measured, 'nothing measured at all')
        self.assertEqual(measured, ['a', 'b', 'c', 'd', 'e', 'f'][: len(measured)])

    def test_a_needs_question_the_clock_cuts_off_is_slow_not_unknown(self):
        def handler(request):
            if request.url.path.endswith('/v1/messages') and b'"tools"' not in request.content:
                time.sleep(0.2)
            return _server()(request)

        record = _measure(handler, until=time.monotonic() + 0.15)
        entry = record['models'].get(MODEL)
        self.assertIsNotNone(entry)
        self.assertEqual(entry['needs'], compat.SLOW)
        self.assertEqual(entry['verdict'], compat.SLOW)

    def test_a_server_that_dies_on_the_needs_question_leaves_it_unknown(self):
        def handler(request):
            if request.url.path.endswith('/v1/messages') and b'"tools"' not in request.content:
                raise httpx.ConnectError('gone')
            return _server()(request)

        entry = _measure(handler)['models'][MODEL]
        self.assertEqual(entry['tools'], serverprobe.TOOLS)
        self.assertIsNone(entry['needs'])
        self.assertIsNone(entry['verdict'])

    def test_prose_for_a_tool_call_is_no_tools_per_model(self):
        entry = _measure(_server(tools_reply=False))['models'][MODEL]
        self.assertEqual(entry['tools'], serverprobe.NO_TOOLS)

    def test_a_spent_budget_with_no_call_is_unknown_not_no_tools(self):
        """Qwen3.6-35B on an MLX server, 2026-10-17: the tool probe's whole budget went to
        thinking, the reply stopped at `max_tokens` with no block at all, and the probe
        wrote `no-tools` for a server that calls the tool the moment it has room. A spent
        budget is NO reply, and unknown withdraws nothing."""

        def handler(request):
            if b'"tools"' in request.content:
                return httpx.Response(
                    200,
                    json={
                        'content': [],
                        'stop_reason': 'max_tokens',
                        'usage': {'input_tokens': 40, 'output_tokens': compat._PROBE_MAX_TOKENS},
                    },
                )
            return _messages_reply(request)

        entry = _measure(handler)['models'][MODEL]
        self.assertEqual(entry['tools'], serverprobe.TOOL_SUPPORT_UNKNOWN)

    def test_the_probe_budget_leaves_room_to_think_before_the_call(self):
        """128 held a call and not the thinking in front of it (the measured preamble was
        ~140 tokens, and a model that thinks longer is a model, not a defect)."""
        self.assertGreaterEqual(compat._PROBE_MAX_TOKENS, 1024)


if __name__ == '__main__':
    unittest.main()
