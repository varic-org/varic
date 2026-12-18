"""A model call that fails in transit is sent again before any caller sees it (`resend.py`).

The failure this answers: 2026-12-17, a setup run's 23rd call to OpenRouter broke off with
"no reason given" and the whole run ended. Every other refusal still raises at once, and so
does the caller's Stop.

Run: cd services && python3 -m unittest llm_core.providers.tests.test_resend -v
"""

import json
import os
import threading
import time
import unittest
from unittest import mock

import httpx

from llm_core import vendor_complete as vc
from llm_core import vendor_tools as vt
from llm_core.providers import base, resend, sse, target

HOST = 'http://127.0.0.1:8080'
MODEL = 'endpoint/qwen3:8b'
TOOLS = [{'name': 'read_file', 'description': 'Read.', 'input_schema': {'type': 'object'}}]
ASK = [{'role': 'user', 'content': 'read the readme'}]


def _chunk(delta, finish=None):
    return f'data: {json.dumps({"choices": [{"delta": delta, "finish_reason": finish}]})}\n\n'


ANSWER = [_chunk({'content': 'all '}), _chunk({'content': 'done'}, 'stop'), 'data: [DONE]\n\n']
BROKEN = [_chunk({'content': 'all '}), f'data: {json.dumps({"error": {"message": ""}})}\n\n']
SHORT = [_chunk({'content': 'all '})]


def _streamed(lines):
    def body():
        for line in lines:
            if isinstance(line, Exception):
                raise line
            yield line.encode()

    return httpx.Response(200, headers={'content-type': 'text/event-stream'}, content=body())


def _whole(status, body):
    return httpx.Response(status, json=body)


class _Script:
    """A transport that answers each request with the next scripted reply."""

    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    def __call__(self, request):
        self.seen.append(json.loads(request.content))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    @property
    def transport(self):
        return httpx.MockTransport(self)


class _Resend(unittest.TestCase):
    def setUp(self):
        for patcher in (
            mock.patch.dict(os.environ, {}, clear=False),
            mock.patch.object(resend, 'BACKOFF_S', (0.01, 0.01)),
            mock.patch.object(sse, 'IDLE_S', 0.4),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        os.environ.pop('VARIC_ENDPOINT_BASE_URL', None)
        os.environ.pop('VARIC_OPENROUTER_BASE_URL', None)
        base._SERVER_FACTS.clear()
        self.addCleanup(base._SERVER_FACTS.clear)
        target.resolve(
            'endpoint', '', base_url=HOST, execution_mode='local', wire='chat-completions'
        )

    def ask(self, script, **kw):
        return vc.complete(
            'endpoint', MODEL, '', 'hi', base_url=HOST, transport=script.transport, **kw
        )

    def round_(self, script):
        return vt.tool_round(
            'endpoint', MODEL, '', ASK, TOOLS, base_url=HOST, transport=script.transport
        )

    def router(self, script):
        return vc.complete(
            'openrouter', 'openrouter/m/x', 'sk-or', 'hi', transport=script.transport
        )


class BrokenStreamsAreSentAgain(_Resend):
    def test_a_broken_answer_then_a_whole_one_is_answered_once(self):
        script = _Script(_streamed(BROKEN), _streamed(ANSWER))
        with self.assertLogs('llm_core.providers.resend', 'WARNING') as logs:
            result = self.ask(script)
        self.assertEqual(result.text, 'all done')
        self.assertEqual(len(script.seen), 2)
        self.assertEqual(script.seen[0], script.seen[1])
        self.assertIn('your server call failed on attempt 1', logs.output[0])
        self.assertIn('broke off its answer with an error: no reason given', logs.output[0])

    def test_three_broken_answers_end_in_the_same_sentence_after_three_tries(self):
        script = _Script(*[_streamed(BROKEN) for _ in range(3)])
        with self.assertRaises(base.VendorRefused) as caught, self.assertLogs(level='WARNING'):
            self.ask(script)
        self.assertIsInstance(caught.exception, base.Blip)
        self.assertEqual(
            str(caught.exception), 'your server broke off its answer with an error: no reason given'
        )
        self.assertEqual(len(script.seen), 3)

    def test_an_answer_that_ends_early_is_sent_again(self):
        script = _Script(_streamed(SHORT), _streamed(ANSWER))
        with self.assertLogs(level='WARNING'):
            self.assertEqual(self.ask(script).text, 'all done')
        self.assertEqual(len(script.seen), 2)

    def test_a_connection_dropped_mid_answer_is_sent_again(self):
        dropped = _streamed([*SHORT, httpx.ReadError('connection reset by peer')])
        script = _Script(dropped, _streamed(ANSWER))
        with self.assertLogs(level='WARNING'):
            self.assertEqual(self.ask(script).text, 'all done')

    def test_a_broken_tool_call_is_not_doubled_by_the_resend(self):
        call = {'index': 0, 'id': 'c1', 'function': {'name': 'read_file', 'arguments': '{"pa'}}
        rest = {'index': 0, 'function': {'arguments': 'th": "README.md"}'}}
        whole = [_chunk({'tool_calls': [call]}), _chunk({'tool_calls': [rest]}, 'tool_calls')]
        script = _Script(_streamed([_chunk({'tool_calls': [call]})]), _streamed(whole))
        with self.assertLogs(level='WARNING'):
            result = self.round_(script)
        self.assertEqual(
            result.tool_calls, [{'id': 'c1', 'name': 'read_file', 'input': {'path': 'README.md'}}]
        )

    def test_a_server_gone_quiet_earns_one_resend_only(self):
        def stalled():
            yield SHORT[0].encode()
            time.sleep(5)

        quiet = httpx.Response(
            200, headers={'content-type': 'text/event-stream'}, content=stalled()
        )
        script = _Script(quiet, httpx.Response(200, headers=quiet.headers, content=stalled()))
        started = time.monotonic()
        with self.assertRaises(base.Blip) as caught, self.assertLogs(level='WARNING'):
            self.ask(script, timeout=20)
        self.assertIn('in the middle of its answer, so Varic hung up', str(caught.exception))
        self.assertEqual(len(script.seen), 2)
        self.assertLess(time.monotonic() - started, 3)


class GatewayBlipsAreSentAgain(_Resend):
    ok = {'choices': [{'message': {'content': 'ok'}, 'finish_reason': 'stop'}], 'usage': {}}

    def test_the_answer_that_ended_the_setup_run_is_sent_again(self):
        # What OpenRouter answered on 2026-12-17: a 200 whose choice failed, with no reason.
        failed = {'choices': [{'message': {'content': ''}, 'finish_reason': 'error'}]}
        script = _Script(_whole(200, failed), _whole(200, self.ok))
        with self.assertLogs(level='WARNING'):
            self.assertEqual(self.router(script).text, 'ok')

    def test_an_upstream_overload_or_rate_limit_is_sent_again(self):
        for status, error in (
            (502, {'message': 'Provider returned error'}),
            (503, {'message': 'overloaded'}),
            (429, {'message': 'Rate limit exceeded'}),
        ):
            with self.subTest(status=status):
                script = _Script(_whole(status, {'error': error}), _whole(200, self.ok))
                with self.assertLogs(level='WARNING'):
                    self.assertEqual(self.router(script).text, 'ok')
                self.assertEqual(len(script.seen), 2)

    def test_an_error_body_naming_an_upstream_failure_is_sent_again(self):
        error = {'error': {'code': 502, 'message': 'Provider returned error'}}
        script = _Script(_whole(200, error), _whole(200, self.ok))
        with self.assertLogs(level='WARNING'):
            self.assertEqual(self.router(script).text, 'ok')


class RefusalsAreNotSentAgain(_Resend):
    def test_a_refusal_a_resend_would_meet_again_raises_on_the_first_try(self):
        for status, error in (
            (404, {'message': 'Paid model training violation'}),
            (401, {'message': 'No auth credentials found'}),
            (403, {'message': 'Forbidden'}),
            (402, {'message': 'Insufficient credits'}),
            (400, {'message': 'bad request'}),
            (429, {'message': 'Quota exceeded, limit: 0'}),
        ):
            with self.subTest(status=status):
                script = _Script(_whole(status, {'error': error}))
                with self.assertRaises(base.VendorRefused) as caught:
                    self.router(script)
                self.assertNotIsInstance(caught.exception, base.Blip)
                self.assertEqual(len(script.seen), 1)

    def test_an_error_event_naming_a_dead_key_is_not_sent_again(self):
        error = {'error': {'code': 401, 'message': 'User not found.'}}
        script = _Script(_streamed([f'data: {json.dumps(error)}\n\n']))
        with self.assertRaises(base.VendorRefused):
            self.ask(script)
        self.assertEqual(len(script.seen), 1)

    def test_a_server_that_is_not_there_is_not_sent_again(self):
        script = _Script(httpx.ConnectError('connection refused'))
        with self.assertRaises(base.VendorRefused) as caught:
            self.ask(script)
        self.assertNotIsInstance(caught.exception, base.Blip)
        self.assertEqual(len(script.seen), 1)

    def test_the_ceiling_is_not_sent_again(self):
        def slow():
            yield SHORT[0].encode()
            time.sleep(3)

        script = _Script(
            httpx.Response(200, headers={'content-type': 'text/event-stream'}, content=slow())
        )
        with self.assertRaises(base.VendorRefused) as caught:
            self.ask(script, timeout=0.3)
        self.assertIn('was still answering after', str(caught.exception))
        self.assertNotIsInstance(caught.exception, base.Blip)
        self.assertEqual(len(script.seen), 1)


class TheCeilingHoldsAcrossResends(_Resend):
    def test_no_resend_is_sent_when_the_wait_would_pass_the_calls_ceiling(self):
        script = _Script(_streamed(BROKEN), _streamed(ANSWER))
        started = time.monotonic()
        with (
            mock.patch.object(resend, 'BACKOFF_S', (5.0, 5.0)),
            self.assertRaises(base.Blip),
        ):
            self.ask(script, timeout=2)
        self.assertLess(time.monotonic() - started, 1)
        self.assertEqual(len(script.seen), 1)

    def test_a_resend_gets_only_what_is_left_of_the_ceiling(self):
        lefts = []
        attempts = iter([sse.cut_short('endpoint'), 'answer'])

        def call(left):
            lefts.append(left)
            reply = next(attempts)
            if isinstance(reply, Exception):
                raise reply
            return reply

        with mock.patch.object(resend, 'BACKOFF_S', (0.3, 0.3)), self.assertLogs(level='WARNING'):
            self.assertEqual(resend.resent('endpoint', 10, call), 'answer')
        self.assertAlmostEqual(lefts[0], 10, delta=0.1)
        self.assertLess(lefts[1], 9.8)


class StopDuringTheWait(_Resend):
    def test_stop_during_the_wait_hangs_up_at_once_and_sends_nothing_more(self):
        script = _Script(_streamed(BROKEN), _streamed(ANSWER))
        stop = threading.Event()
        threading.Timer(0.2, stop.set).start()
        started = time.monotonic()
        with (
            mock.patch.object(resend, 'BACKOFF_S', (5.0, 5.0)),
            vt.stop_on(stop),
            self.assertRaises(vt.StreamStopped),
            self.assertLogs(level='WARNING'),
        ):
            self.ask(script)
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertEqual(len(script.seen), 1)


if __name__ == '__main__':
    unittest.main()
