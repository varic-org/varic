"""Every call to a user's server streams (`providers/sse.py`), and nothing a caller reads changes.

The failure this answers: a thinking model behind a Cloudflare Tunnel took over 100 s before its
first byte, so Cloudflare answered 524 for a server that was working. Streamed, the answer is
read as it is written, under an idle clock and a ceiling instead of one total timeout.

Run: cd services && python3 -m unittest llm_core.providers.tests.test_endpoint_stream -v
"""

import json
import os
import threading
import time
import unittest
from unittest import mock

import httpx

from credentials_core.checks import fake_servers_harness as fake
from llm_core import vendor_complete as vc
from llm_core import vendor_tools as vt
from llm_core.providers import base, resend, sse, target

HOST = 'http://127.0.0.1:8080'
MODEL = 'endpoint/qwen3:8b'
TOOLS = [{'name': 'read_file', 'description': 'Read.', 'input_schema': {'type': 'object'}}]
WIRES = ('messages', 'chat-completions')


class _Server(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, {}, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop('VARIC_ENDPOINT_BASE_URL', None)
        base._SERVER_FACTS.clear()
        self.addCleanup(base._SERVER_FACTS.clear)
        for patcher in (
            mock.patch.object(sse, 'IDLE_S', 0.4),
            mock.patch.object(resend, 'BACKOFF_S', (0.01, 0.01)),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def serve(self, server, wire='messages'):
        target.resolve('endpoint', '', base_url=HOST, execution_mode='local', wire=wire)
        # One fake at a time: `serving` wraps whatever `httpx.Client` is, so a second one
        # entered inside the first would hand every request to the first.
        if getattr(self, '_serving', None):
            self._serving.__exit__(None, None, None)
        self._serving = fake.serving(server)
        self._serving.__enter__()
        return server

    def tearDown(self):
        if getattr(self, '_serving', None):
            self._serving.__exit__(None, None, None)

    def ask(self, prompt='what is a unit test', **kw):
        return vc.complete('endpoint', MODEL, '', prompt, base_url=HOST, **kw)


class LongWaitsSucceed(_Server):
    def test_a_slow_first_byte_then_a_steady_stream_is_answered(self):
        # Silent for longer than the idle clock before the first piece (a long prompt being
        # read), then a steady stream: the idle clock starts with the answer, not the request.
        for wire in WIRES:
            with self.subTest(wire=wire):
                self.serve(fake.FakeServer(first_s=0.8), wire)
                started = time.monotonic()
                result = self.ask(timeout=5)
                self.assertGreater(time.monotonic() - started, 0.8)
                self.assertEqual(
                    result.text.strip(), 'A unit test checks one small piece of code works.'
                )

    def test_an_answer_longer_than_the_idle_clock_is_answered_whole(self):
        # 500 numbers at 5 ms a piece: past the idle clock in total, never idle.
        self.serve(fake.FakeServer(), 'chat-completions')
        started = time.monotonic()
        with mock.patch.object(fake, 'PACE_S', 0.005):
            result = self.ask('count from 1 to 500', timeout=30)
        self.assertGreater(time.monotonic() - started, sse.IDLE_S)
        self.assertEqual(result.text.split(), [str(i) for i in range(1, 501)])

    def test_the_request_asks_to_stream(self):
        for wire in WIRES:
            with self.subTest(wire=wire):
                server = self.serve(fake.FakeServer(), wire)
                self.ask()
                self.assertTrue(server.bodies[-1]['stream'])
        self.assertEqual(server.bodies[-1]['stream_options'], {'include_usage': True})


class SameResultsAsAWholeReply(_Server):
    def test_tool_calls_split_across_chunks_come_back_whole_on_both_wires(self):
        for wire in WIRES:
            with self.subTest(wire=wire):
                self.serve(fake.FakeServer(), wire)
                result = vt.tool_round(
                    'endpoint', MODEL, '', [{'role': 'user', 'content': 'read the changelog'}],
                    TOOLS, base_url=HOST,
                )  # fmt: skip
                self.assertEqual(
                    [(c['name'], c['input']) for c in result.tool_calls],
                    [('read_file', {'path': 'README.md'}), ('read_file', {'path': 'CHANGELOG.md'})],
                )
                self.assertTrue(all(c['id'] for c in result.tool_calls))
                self.assertEqual(result.stop_reason, 'tool_use')

    def test_usage_and_stop_reason_survive(self):
        for wire in WIRES:
            with self.subTest(wire=wire):
                server = self.serve(fake.FakeServer(), wire)
                result = self.ask()
                self.assertGreater(result.input_tokens, 0)
                self.assertGreater(result.output_tokens, 0)
                self.assertEqual(result.stop_reason, 'end_turn' if wire == 'messages' else 'stop')
                self.assertEqual(result.model, 'qwen3:8b')
                self.assertTrue(server.bodies[-1]['stream'])

    def test_a_streamed_budget_spent_thinking_is_still_spent_thinking(self):
        for wire in WIRES:
            with self.subTest(wire=wire):
                self.serve(fake.FakeServer(thinks=5000, switch=False), wire)
                with self.assertRaises(base.SpentThinking):
                    self.ask(max_tokens=256)

    def test_a_tool_round_that_streams_only_thinking_to_the_limit_is_spent_thinking(self):
        for wire in WIRES:
            with self.subTest(wire=wire):
                self.serve(fake.FakeServer(thinks=5000, switch=False), wire)
                with self.assertRaises(base.SpentThinking):
                    vt.tool_round('endpoint', MODEL, '', [{'role': 'user', 'content': 'hi'}],
                                  TOOLS, base_url=HOST, max_tokens=256)  # fmt: skip

    def test_thinking_that_stops_on_its_own_is_a_round_that_wrote_nothing(self):
        for wire in WIRES:
            with self.subTest(wire=wire):
                self.serve(fake.FakeServer(blank=1), wire)
                result = vt.tool_round('endpoint', MODEL, '', [{'role': 'user', 'content': 'hi'}],
                                       TOOLS, base_url=HOST)  # fmt: skip
                self.assertTrue(vt.wrote_nothing(result))
                self.assertEqual(result.stop_reason, 'end_turn' if wire == 'messages' else 'stop')


class ServersThatWillNotStream(_Server):
    def test_a_server_that_ignores_the_flag_is_answered_and_not_asked_again(self):
        for wire in WIRES:
            with self.subTest(wire=wire):
                base._SERVER_FACTS.clear()
                server = self.serve(fake.FakeServer(stream=False), wire)
                self.assertTrue(self.ask().text)
                self.assertTrue(self.ask().text)
                self.assertEqual([b.get('stream') for b in server.bodies], [True, None])

    def test_a_server_that_rejects_stream_options_still_streams_without_it(self):
        server = self.serve(fake.FakeServer(rejects=('stream_options',)), 'chat-completions')
        self.assertTrue(self.ask().text)
        self.assertTrue(self.ask().text)
        sent = [(b.get('stream'), 'stream_options' in b) for b in server.bodies]
        self.assertEqual(sent, [(True, True), (True, False), (True, False)])

    def test_a_server_that_rejects_streaming_is_posted_whole_from_then_on(self):
        server = self.serve(fake.FakeServer(rejects=('stream',)), 'messages')
        self.assertTrue(self.ask().text)
        self.assertTrue(self.ask().text)
        self.assertEqual([b.get('stream') for b in server.bodies], [True, None, None])

    def test_a_400_about_something_else_costs_no_extra_round_trip(self):
        server = self.serve(fake.FakeServer(rejects=('max_tokens',)), 'chat-completions')
        with self.assertRaises(base.VendorRefused):
            self.ask()
        self.assertEqual(len(server.bodies), 1)


class Clocks(_Server):
    def test_a_server_gone_quiet_mid_answer_is_cut_by_the_idle_clock(self):
        for wire in WIRES:
            with self.subTest(wire=wire):
                self.serve(fake.FakeServer(stall_after=2), wire)
                started = time.monotonic()
                with self.assertRaises(base.VendorRefused) as caught:
                    self.ask(timeout=20)
                self.assertLess(time.monotonic() - started, 3)
                self.assertIn(
                    'in the middle of its answer, so Varic hung up', str(caught.exception)
                )

    def test_an_answer_past_the_ceiling_is_cut_with_its_own_sentence(self):
        self.serve(fake.FakeServer(), 'chat-completions')
        with self.assertRaises(base.VendorRefused) as caught:
            self.ask('count from 1 to 500', timeout=1)
        self.assertIn('was still answering after 1 s', str(caught.exception))

    def test_stop_mid_stream_ends_the_call_quickly(self):
        for wire in WIRES:
            with self.subTest(wire=wire):
                self.serve(fake.FakeServer(), wire)
                stop = threading.Event()
                threading.Timer(0.3, stop.set).start()
                started = time.monotonic()
                with vt.stop_on(stop), self.assertRaises(vt.StreamStopped):
                    self.ask('count from 1 to 500', timeout=30)
                self.assertLess(time.monotonic() - started, 1.5)


def _raw(lines):
    def handler(request):
        content = iter([line.encode() for line in lines])
        return httpx.Response(200, headers={'content-type': 'text/event-stream'}, content=content)

    return httpx.MockTransport(handler)


class BrokenStreams(_Server):
    def setUp(self):
        super().setUp()
        target.resolve(
            'endpoint', '', base_url=HOST, execution_mode='local', wire='chat-completions'
        )

    def chunk(self, delta, finish=None):
        return f'data: {json.dumps({"choices": [{"delta": delta, "finish_reason": finish}]})}\n\n'

    def test_a_stream_that_ends_before_it_finishes_is_named(self):
        transport = _raw([self.chunk({'content': 'half an ans'})])
        with self.assertRaises(base.VendorRefused) as caught:
            self.ask(transport=transport)
        self.assertIn('stopped sending before its answer was finished', str(caught.exception))

    def test_an_error_event_mid_stream_is_named_in_the_servers_words(self):
        error = {'error': {'message': 'out of memory'}}
        transport = _raw([self.chunk({'content': 'a'}), f'data: {json.dumps(error)}\n\n'])
        with self.assertRaises(base.VendorRefused) as caught:
            self.ask(transport=transport)
        self.assertIn('broke off its answer with an error: out of memory', str(caught.exception))

    def test_an_unnumbered_whole_tool_call_is_read(self):
        call = {'id': 'x1', 'function': {'name': 'read_file', 'arguments': {'path': 'a.py'}}}
        lines = [
            self.chunk({'tool_calls': [call]}),
            self.chunk({}, 'tool_calls'),
            'data: [DONE]\n\n',
        ]
        result = vt.tool_round(
            'endpoint', MODEL, '', [{'role': 'user', 'content': 'x'}], TOOLS, base_url=HOST,
            transport=_raw(lines),
        )  # fmt: skip
        self.assertEqual(
            result.tool_calls, [{'id': 'x1', 'name': 'read_file', 'input': {'path': 'a.py'}}]
        )


if __name__ == '__main__':
    unittest.main()
