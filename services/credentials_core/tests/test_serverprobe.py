"""The wire check, and the budget the whole conversation runs under.

Run from services/:
    python -m unittest credentials_core.tests.test_serverprobe -v

`test_endpoint_connect.py` is about what a connect SAYS; this is about what it DOES — the
second call it makes, and the bytes and seconds it refuses to spend on a stranger — and
about the tool question `compat` asks after it.

The fixtures come from that sibling rather than being copied. Two fixtures for one server
shape is the same defect as two normalisers for one stored URL, which is what half of this
file is about.

Hermetic: `httpx.Client` is patched to drive real httpx through a `MockTransport`.
"""

import json
import time
import unittest
from unittest.mock import patch

import httpx

from .. import bounded, compat, modelcaps, serverprobe
from .test_endpoint_connect import (
    LOCAL_URL,
    MESSAGES_PATH,
    MODELS_PATH,
    SECRET,
    _connect,
    _listing,
    _openai_only,
    _serving,
)

MODEL = 'qwen2.5-coder:7b'


def _probe(secret=SECRET, url=LOCAL_URL):
    return _connect(secret, url)


class AServerThatCannotRunAModelIsRefusedByName(unittest.TestCase):
    """A box that lists models and serves neither inference route tested green, stored,
    filled the model picker, and then failed every turn — under a sentence that said
    "retry", which is the one thing that cannot help."""

    def test_a_server_that_lists_models_but_does_not_serve_the_messages_api_is_refused(self):
        with _serving(_openai_only(MODEL)):
            verdict = _probe()
        self.assertFalse(verdict.ok)
        self.assertEqual(verdict.error, serverprobe.NOT_THE_MESSAGES_API.format(code=404))

    def test_the_sentence_names_the_protocol_and_a_remedy_that_exists(self):
        """A refusal a person cannot act on is a 404 with extra steps. LiteLLM in front of
        an OpenAI-only server is the fix, and the connect form already mentions it."""
        with _serving(_openai_only(MODEL)):
            error = _probe().error
        self.assertIn('/v1/messages', error)
        self.assertIn('LiteLLM', error)

    def test_a_method_not_allowed_is_the_same_answer(self):
        """Some servers route the path and reject the verb. Same fact, same remedy."""

        def handler(request):
            if request.url.path.endswith(MODELS_PATH):
                return httpx.Response(200, json={'data': [{'id': MODEL}]})
            return httpx.Response(405)

        with _serving(handler):
            self.assertEqual(_probe().error, serverprobe.NOT_THE_MESSAGES_API.format(code=405))

    def test_nothing_the_refusing_server_said_reaches_the_published_error(self):
        shout = 'INTERNAL: db_password=hunter2'

        def handler(request):
            if request.url.path.endswith(MODELS_PATH):
                return httpx.Response(200, json={'data': [{'id': MODEL}]})
            return httpx.Response(404, json={'detail': shout})

        with _serving(handler):
            error = _probe().error
        self.assertNotIn('hunter2', error)
        self.assertNotIn(SECRET, error)

    def test_a_server_that_speaks_the_wire_passes_and_still_lists_its_models(self):
        with _serving(_listing(MODEL, 'llama3.3:70b')):
            verdict = _probe()
        self.assertTrue(verdict.ok, verdict.error)
        self.assertEqual(verdict.models, (MODEL, 'llama3.3:70b'))


class TheWireCheckAsksTheSmallestRealQuestion(unittest.TestCase):
    def _posted(self, handler=None):
        seen = []

        def record(request):
            seen.append(request)
            return (handler or _listing(MODEL, 'other'))(request)

        with _serving(record):
            verdict = _probe()
        posts = [r for r in seen if r.url.path.endswith(MESSAGES_PATH)]
        return verdict, posts

    def test_it_posts_to_the_messages_route_with_the_first_listed_model(self):
        import json

        verdict, posts = self._posted()
        self.assertTrue(verdict.ok, verdict.error)
        body = json.loads(posts[0].content)
        self.assertNotIn('tools', body)
        # The server's OWN id, straight off its listing: a 404 can then never mean "no such
        # model", which is what makes the refusal above safe to name a protocol.
        self.assertEqual(body['model'], MODEL)
        self.assertEqual(body['max_tokens'], 1)

    def test_it_carries_the_connections_headers_exactly_like_a_real_call(self):
        """`llm_core/providers/endpoint.py::_wire` is the spec: both key spellings and the
        version header. A probe sending different headers has validated a different call."""
        _, posts = self._posted()
        headers = posts[0].headers
        self.assertEqual(headers['x-api-key'], SECRET)
        self.assertEqual(headers['authorization'], f'Bearer {SECRET}')
        self.assertEqual(headers['anthropic-version'], '2023-06-01')

    def test_a_key_the_messages_route_alone_rejects_names_the_key(self):
        def handler(request):
            if request.url.path.endswith(MODELS_PATH):
                return httpx.Response(200, json={'data': [{'id': MODEL}]})
            return httpx.Response(401, json={'error': 'no'})

        with _serving(handler):
            verdict = _probe()
        self.assertFalse(verdict.ok)
        self.assertIn('rejected that key', verdict.error)
        self.assertIn('401', verdict.error)


class EveryAMBIGUOUSANSWERPasses(unittest.TestCase):
    """UNKNOWN IS NOT NO — `modelcaps`' rule, applied to the one check that CAN refuse a
    server already proven reachable and holding models. Refusing here on anything but "no
    such route" would tell someone their working box speaks the wrong protocol."""

    def test_a_server_that_dislikes_the_payload_still_serves_the_route(self):
        """Verbatim from the live Ollama: an embedding model answers 400 `"nomic-embed-text"
        does not support chat`. The route is there; this model is not the one to run."""
        with _serving(_listing(MODEL, messages=400)):
            self.assertTrue(_probe().ok)

    def test_a_server_error_on_the_wire_check_is_not_a_protocol_verdict(self):
        for status in (500, 502, 429):
            with self.subTest(status), _serving(_listing(MODEL, messages=status)):
                self.assertTrue(_probe().ok)

    def test_a_cold_model_that_times_out_does_not_cost_the_connection(self):
        """Loading a 70B into memory takes longer than one read timeout, and the box is
        fine. The discovery call already proved it is reachable."""

        def handler(request):
            if request.url.path.endswith(MODELS_PATH):
                return httpx.Response(200, json={'data': [{'id': MODEL}]})
            raise httpx.ReadTimeout('still loading')

        with _serving(handler):
            verdict = _probe()
        self.assertTrue(verdict.ok, verdict.error)
        self.assertEqual(verdict.models, (MODEL,))


class TheProbeSpendsBoundedBytesAndSeconds(unittest.TestCase):
    """The far end is a machine varic does not run, and after the cloud plane learned to
    store one of these it is varic's own backend making the call."""

    def test_a_body_bigger_than_the_cap_is_refused_rather_than_held(self):
        flood = b'{"data": [' + b'{"id": "x"},' * 200_000 + b'{"id": "y"}]}'
        self.assertGreater(len(flood), bounded.MAX_BODY_BYTES)
        with _serving(lambda request: httpx.Response(200, content=flood)):
            verdict = _probe()
        self.assertFalse(verdict.ok)
        self.assertEqual(verdict.error, serverprobe.ANSWER_TOO_LARGE)

    def test_a_body_inside_the_cap_is_read_whole(self):
        ids = tuple(f'model-{i}' for i in range(500))
        with _serving(_listing(*ids)):
            verdict = _probe()
        self.assertTrue(verdict.ok, verdict.error)
        self.assertEqual(len(verdict.models), 500)

    def test_a_budget_already_spent_dials_nothing_at_all(self):
        """The clock is checked BEFORE the request, not only between chunks: a caller whose
        budget is gone must not open one more socket to find that out."""

        def never(request):
            raise AssertionError(f'dialled {request.url} with no budget left')

        with patch.object(serverprobe, 'TOTAL_BUDGET_S', 0), _serving(never):
            verdict = _probe()
        self.assertFalse(verdict.ok)
        self.assertIn('did not finish answering', verdict.error)

    def test_a_spent_budget_stops_the_conversation_with_a_sentence(self):
        with patch.object(serverprobe, 'TOTAL_BUDGET_S', 0), _serving(_listing(MODEL)):
            verdict = _probe()
        self.assertFalse(verdict.ok)
        self.assertIn('did not finish answering', verdict.error)

    def test_the_capability_pass_inherits_the_clock_that_is_already_running(self):
        """It must not start a fresh budget after the listing before it. A pass that did
        would hold a request thread for the sum of two budgets nobody ever added up — and
        `modelcaps` asks Ollama once PER MODEL, so that sum is not small.
        """
        slept = 0.05
        got = {}

        def spy(base_url, headers, ids, until):
            got['left'] = until - time.monotonic()
            return ()

        def handler(request):
            if request.url.path.endswith(MODELS_PATH):
                time.sleep(slept)
            return _listing(MODEL)(request)

        with patch.object(modelcaps, 'embedding_models', spy), _serving(handler):
            self.assertTrue(_probe().ok)
        # Strictly less than a full budget: the clock was started before the slow call, not
        # after it. A fresh `deadline(TOTAL_BUDGET_S)` here would land on the whole budget.
        self.assertLess(got['left'], serverprobe.TOTAL_BUDGET_S - slept * 0.8)

    def test_every_call_carries_a_timeout_on_all_four_phases(self):
        """A read timeout alone leaves the connect and the pool unbounded, which is how a
        half-open socket to a box that went away holds a worker with no clock on it."""
        seen = []
        real = httpx.Client

        def client(*args, **kwargs):
            seen.append(kwargs.get('timeout'))
            kwargs['transport'] = httpx.MockTransport(_listing(MODEL))
            return real(*args, **kwargs)

        with patch('httpx.Client', client):
            self.assertTrue(_probe().ok)
        self.assertTrue(seen)
        for timeout in seen:
            self.assertIsInstance(timeout, httpx.Timeout)
            self.assertLessEqual(timeout.connect, bounded.CONNECT_S)
            # A read is bounded by the CONVERSATION clock: an inference call gets what is
            # left of it (a cold thinking model writes nothing for longer than READ_S), a
            # metadata GET keeps READ_S. Never None, never more than the clock.
            self.assertIsNotNone(timeout.read)
            self.assertLessEqual(timeout.read, max(bounded.READ_S, serverprobe.TOTAL_BUDGET_S))
            self.assertIsNotNone(timeout.pool)


def _tool_answer(handler):
    with _serving(handler):
        return compat._tool_support(LOCAL_URL, {}, MODEL, time.monotonic() + 20)


class WhetherThisModelCanRunATOOLEDTURN(unittest.TestCase):
    """Measured on a real Ollama on 2026-09-15: its shim returns the model's tool call as
    ORDINARY TEXT with `stop_reason: end_turn`, so a step that selected tools gets
    `tool_calls: []` and a JSON blob in the prose — it "succeeds" having read nothing.

    THREE OUTCOMES, AND THE THIRD IS NOT THE SECOND. `unknown` is "we could not ask" — a
    spent budget, a non-200, a body nobody recognises — and it must behave like the
    silence `modelcaps` already treats as selectable: no warning, no refusal.
    """

    def test_the_probe_never_forces_the_tool_choice(self):
        """A `tool_choice` pinning the tool is refused outright by a reasoning model —
        DeepSeek answers `400 "Thinking mode does not support this tool_choice"` — which
        reads as UNKNOWN, so a vendor endpoint with full tool support recorded as unaskable.
        Asserted on the PAYLOAD, because the defect is a key that must not be on the wire."""
        sent = {}

        def capture(url, headers, payload, until):
            sent.update(payload)
            return 200, json.dumps(
                {'content': [{'type': 'tool_use', 'name': 'ping', 'input': {}}]}
            ).encode()

        with patch.object(compat.bounded, 'post', capture):
            compat._tool_support(LOCAL_URL, {}, MODEL, time.monotonic() + 20)
        self.assertIn('tools', sent, 'the probe must still OFFER a tool')
        self.assertNotIn('tool_choice', sent)

    def test_the_probe_budget_can_hold_a_tool_call(self):
        """A measured call to gpt-oss-120b through LiteLLM spent 41 output tokens on the
        smallest possible `ping` call; a budget too small reads every tool server unknown."""
        self.assertGreaterEqual(compat._PROBE_MAX_TOKENS, 64)

    def test_a_tool_use_block_is_tools_and_prose_is_no_tools(self):
        self.assertEqual(_tool_answer(_listing(MODEL)), serverprobe.TOOLS)
        self.assertEqual(_tool_answer(_listing(MODEL, tools=False)), serverprobe.NO_TOOLS)

    def test_a_server_that_rejects_the_tools_key_leaves_the_question_unanswered(self):
        """A 400 is a server that has the route and dislikes this payload — not evidence."""

        def handler(request):
            return httpx.Response(400, json={'error': 'tools are not supported'})

        self.assertEqual(_tool_answer(handler), serverprobe.TOOL_SUPPORT_UNKNOWN)

    def test_a_body_that_is_not_a_message_at_all_leaves_it_unknown(self):
        def handler(request):
            return httpx.Response(200, content=b'<html>a proxy said hello</html>')

        self.assertEqual(_tool_answer(handler), serverprobe.TOOL_SUPPORT_UNKNOWN)

    def test_a_chat_reply_with_no_message_leaves_it_unknown(self):
        """A `choices` entry with no message is not a reply in prose; it is no reply."""

        def handler(request):
            return httpx.Response(200, json={'choices': [{'finish_reason': 'stop'}]})

        with _serving(handler):
            answer = compat._tool_support(LOCAL_URL, {}, MODEL, time.monotonic() + 20, True)
        self.assertEqual(answer, serverprobe.TOOL_SUPPORT_UNKNOWN)

    def test_a_server_that_dies_on_the_tool_question_leaves_it_unknown(self):
        def handler(request):
            raise httpx.ConnectError('the box went away')

        self.assertEqual(_tool_answer(handler), serverprobe.TOOL_SUPPORT_UNKNOWN)

    def test_a_budget_spent_before_it_runs_records_unknown_and_dials_nobody(self):
        def never(request):
            raise AssertionError(f'dialled {request.url} with no budget left')

        with _serving(never):
            answer = compat._tool_support(LOCAL_URL, {}, MODEL, time.monotonic() - 1)
        self.assertEqual(answer, serverprobe.TOOL_SUPPORT_UNKNOWN)


if __name__ == '__main__':
    unittest.main()
