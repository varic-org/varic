"""An OpenRouter call through the relay is tallied at the price its answer states.

pi dials `llm_core.passthrough`, which forwards to the relay (boxlink, served over HTTP as it
is live) on a job token; the relay swaps the workspace's key in and streams OpenRouter's answer
back. The relay records its usage row in the stream's `finally`, AFTER the last byte has gone
out and BEFORE the response ends -- so the end of the answer lags its `data: [DONE]` by a
database write. pi reads to `[DONE]` and hangs up; the turn reads the tally at once. A call
whose answer reached `[DONE]` with its usage read is whole then, however late the upstream
closes. (Live 2026-12-14: both a turn and a ticket came back unpriced through the relay.)

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_llm_proxy_tally
"""

import json
import socket
import threading
import time
from unittest import mock

import httpx
import uvicorn

from boxlink import app as boxlink
from boxlink import llm_proxy
from llm_core import passthrough

from .test_llm_proxy import chunks
from .test_llm_proxy_vendors import WorkspaceJobTestCase

ANSWER = [
    b'data: {"id":"gen-1","choices":[{"index":0,"delta":{"content":"pong"}}]}\n\n',
    b'data: {"id":"gen-1","choices":[],"usage":{"prompt_tokens":7,"completion_tokens":1,'
    b'"cost":0.00011}}\n\n',
    b'data: [DONE]\n\n',
]


class ThroughTheRelay(WorkspaceJobTestCase):
    def setUp(self):
        super().setUp()
        self.reply = lambda r: httpx.Response(
            200, headers={'content-type': 'text/event-stream'}, content=chunks(ANSWER)
        )
        sock = socket.socket()
        sock.bind(('127.0.0.1', 0))
        server = uvicorn.Server(uvicorn.Config(boxlink.app, log_level='warning', lifespan='off'))
        thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(setattr, server, 'should_exit', True)
        while not server.started:
            time.sleep(0.01)
        relay = f'http://127.0.0.1:{sock.getsockname()[1]}/llm/openrouter/v1'
        self.tap = passthrough.register(
            relay, {'Authorization': f'Bearer {self.token}'}, tally=True
        )
        self.addCleanup(passthrough.revoke, self.tap)

    def like_pi(self):
        """Read the answer to `[DONE]`, then hang up."""
        url = passthrough.url(self.tap, '127.0.0.1') + '/chat/completions'
        with httpx.stream('POST', url, json={'model': 'qwen/qwen3.7-flash', 'stream': True},
                          headers={'Authorization': f'Bearer {self.tap}'}, timeout=30) as resp:  # fmt: skip
            self.assertEqual(resp.status_code, 200)
            for line in resp.iter_lines():
                if line == 'data: [DONE]':
                    return

    def test_a_call_whose_answer_reached_done_is_tallied_though_the_relay_ends_late(self):
        record = llm_proxy._record

        def slow(token, **fields):  # the relay's row, written in the stream's finally
            time.sleep(1)
            return record(token, **fields)

        with mock.patch.object(llm_proxy, '_record', slow):
            self.like_pi()
            self.like_pi()
            got = passthrough.tally(self.tap)
        self.assertAlmostEqual(got, 0.00022)
        self.assertEqual(self.seen[0].headers['authorization'], 'Bearer or-ws')

    def test_the_relay_passes_the_usage_on_unchanged(self):
        self.like_pi()
        time.sleep(0.3)
        self.assertAlmostEqual(passthrough.tally(self.tap), 0.00011)
        body = json.loads(self.seen[0].content)
        self.assertEqual(body['usage'], {'include': True}, 'the relay asks OpenRouter for it')
