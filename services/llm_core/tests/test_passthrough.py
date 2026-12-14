"""The local pass-through a CLI dials instead of its vendor: it swaps the real key in for a
token, streams the answer back unchanged, and -- for a token registered to tally -- adds up what
each call's answer says it cost.

  * the bytes reach the CLI unchanged; upstream sees the real key, never the token;
  * a token's calls add up; another token's do not;
  * an error answer is passed on untouched and costs nothing;
  * a 2xx answer with no price, a stream the vendor broke off, or one the CLI left early leaves
    the token's tally unknown -- and the pass-through keeps serving;
  * an unknown token is 404; an extra path a host registered answers itself.

No network beyond loopback. Run from services/:
    python -m unittest llm_core.tests.test_passthrough -v
"""

import http.server
import json
import socket
import threading
import time
import unittest

import httpx

from llm_core import passthrough


def sse(cost):
    usage = {
        'prompt_tokens': 7,
        'completion_tokens': 1,
        **({'cost': cost} if cost is not None else {}),
    }
    events = [{'choices': [{'index': 0, 'delta': {'content': 'pong'}}]},
              {'choices': [], 'usage': usage}]  # fmt: skip
    return (
        b''.join(b'data: ' + json.dumps(e).encode() + b'\n\n' for e in events) + b'data: [DONE]\n\n'
    )


class _Upstream(http.server.BaseHTTPRequestHandler):
    """A gateway: the path's last segment says how to answer."""

    protocol_version = 'HTTP/1.1'
    seen = []

    def do_POST(self):
        self.rfile.read(int(self.headers.get('Content-Length') or 0))
        self.seen.append((self.path, self.headers.get('Authorization')))
        how = self.path.rsplit('/', 1)[-1]
        if how == 'broken':  # chunked, cut off before the end
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Transfer-Encoding', 'chunked')
            self.end_headers()
            self.wfile.write(b'5\r\ndata:\r\n')
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_RDWR)
            return
        if how == 'lagging':  # the whole answer, then a long wait before it ends
            body = sse(0.002)
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Transfer-Encoding', 'chunked')
            self.end_headers()
            self.wfile.write(b'%x\r\n%s\r\n' % (len(body), body))
            self.wfile.flush()
            time.sleep(1)
            self.wfile.write(b'0\r\n\r\n')
            return
        if how == 'slow':  # keeps writing long after a client would have left
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Transfer-Encoding', 'chunked')
            self.end_headers()
            try:
                for _ in range(200):
                    self.wfile.write(b'7\r\ndata: x\r\n')
                    self.wfile.flush()
                    time.sleep(0.01)
            except OSError:
                pass
            return
        status, body, kind = {
            'priced': (200, sse(0.002), 'text/event-stream'),
            'cheap': (200, sse(0.0005), 'text/event-stream'),
            'unpriced': (200, sse(None), 'text/event-stream'),
            'json': (200, json.dumps({'usage': {'cost': 0.001}}).encode(), 'application/json'),
            'refused': (429, b'{"error":{"message":"slow down"}}', 'application/json'),
        }[how]
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class PassThrough(unittest.TestCase):
    def setUp(self):
        _Upstream.seen = []
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _Upstream)
        server.daemon_threads = True
        server.handle_error = lambda *a: None  # a client that left is the point of a test
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.upstream = f'http://127.0.0.1:{server.server_address[1]}/api/v1'

    def token(self, tally=True):
        token = passthrough.register(self.upstream, {'Authorization': 'Bearer real'}, tally=tally)
        self.addCleanup(passthrough.revoke, token)
        return token

    def call(self, token, how):
        return httpx.post(passthrough.url(token, '127.0.0.1') + f'/chat/{how}', json={},
                          headers={'Authorization': f'Bearer {token}'}, timeout=10)  # fmt: skip

    def settled(self, token):
        deadline = time.monotonic() + 5
        while passthrough.TALLIES[token].open and time.monotonic() < deadline:
            time.sleep(0.01)

    def test_the_answer_is_passed_on_unchanged_with_the_real_key_upstream(self):
        token = self.token()
        got = self.call(token, 'priced')
        self.assertEqual((got.status_code, got.content), (200, sse(0.002)))
        self.assertEqual(_Upstream.seen, [('/api/v1/chat/priced', 'Bearer real')])

    def test_a_tokens_calls_add_up_and_another_tokens_do_not(self):
        one, other = self.token(), self.token()
        self.call(one, 'priced')
        self.call(one, 'json')
        self.call(other, 'cheap')
        self.assertAlmostEqual(passthrough.tally(one), 0.003)
        self.assertAlmostEqual(passthrough.tally(other), 0.0005)

    def test_an_error_answer_is_passed_on_and_costs_nothing(self):
        token = self.token()
        got = self.call(token, 'refused')
        self.assertEqual((got.status_code, got.json()['error']['message']), (429, 'slow down'))
        self.call(token, 'cheap')
        self.assertAlmostEqual(passthrough.tally(token), 0.0005)

    def test_a_2xx_answer_with_no_price_leaves_the_tally_unknown(self):
        token = self.token()
        self.call(token, 'priced')
        self.call(token, 'unpriced')
        self.assertIsNone(passthrough.tally(token))

    def test_a_stream_the_vendor_broke_off_is_unknown_and_serving_goes_on(self):
        token = self.token()
        with self.assertRaises(httpx.HTTPError):
            self.call(token, 'broken')
        self.settled(token)
        self.assertIsNone(passthrough.tally(token))
        again = self.token()
        self.assertEqual(self.call(again, 'priced').status_code, 200)
        self.assertAlmostEqual(passthrough.tally(again), 0.002)

    def test_a_stream_the_cli_left_early_is_unknown(self):
        token = self.token()
        with httpx.stream('POST', passthrough.url(token, '127.0.0.1') + '/chat/slow', json={},
                          timeout=10) as resp:  # fmt: skip
            next(resp.iter_bytes())
        self.settled(token)
        self.assertIsNone(passthrough.tally(token))

    def test_a_call_is_counted_before_the_cli_has_its_done(self):
        # The relay ends its answer only after its own bookkeeping; pi hangs up at [DONE] and
        # the turn reads the tally at once. The call is whole by then.
        token = self.token()
        url = passthrough.url(token, '127.0.0.1') + '/chat/lagging'
        with httpx.stream('POST', url, json={}, timeout=10) as resp:
            for line in resp.iter_lines():
                if line == 'data: [DONE]':
                    break
            self.assertAlmostEqual(passthrough.tally(token), 0.002)

    def test_a_call_still_open_is_not_a_whole_tally(self):
        token = self.token()
        passthrough.TALLIES[token].open = 1
        self.assertIsNone(passthrough.tally(token))

    def test_a_token_that_tallies_nothing_has_no_tally(self):
        token = self.token(tally=False)
        self.assertEqual(self.call(token, 'priced').status_code, 200)
        self.assertIsNone(passthrough.tally(token))
        self.assertNotIn(token, passthrough.TALLIES)

    def test_a_tally_with_no_calls_is_zero(self):
        self.assertEqual(passthrough.tally(self.token()), 0)

    def test_an_unknown_token_is_404(self):
        self.assertEqual(self.call('nobody', 'priced').status_code, 404)
        self.assertEqual(_Upstream.seen, [])

    def test_a_hosts_own_path_answers_itself(self):
        passthrough.PATHS['__echo'] = lambda token, body: {'token': token, 'got': json.loads(body)}
        self.addCleanup(passthrough.PATHS.pop, '__echo')
        got = httpx.post(passthrough.url('t1', '127.0.0.1') + '/__echo', json={'a': 1})
        self.assertEqual(got.json(), {'token': 't1', 'got': {'a': 1}})

    def test_revoking_forgets_the_token(self):
        token = self.token()
        passthrough.revoke(token)
        self.assertEqual(self.call(token, 'priced').status_code, 404)
        self.assertNotIn(token, passthrough.TALLIES)


if __name__ == '__main__':
    unittest.main()
