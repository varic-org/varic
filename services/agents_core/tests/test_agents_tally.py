"""An agent's turn on OpenRouter is priced at what OpenRouter's answers say each call cost.

pi states no price for an OpenRouter model, but every answer carries `usage.cost`. So pi always
dials the pass-through (`llm_core.passthrough`), sandbox or not: it forwards each call unchanged
to where pi would have gone (OpenRouter on this computer's own key, Varic's relay on a pass or
a job token) and adds up the answers. The turn's cost is that sum -- or unpriced when any
answer had no price -- and says the vendor priced it.

Run from services/:
    python -m unittest agents_core.tests.test_agents_tally -v
"""

import http.server
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from agents_core import proxy, sandbox, turn
from agents_core.harnesses import Pi
from agents_core.login import Login, from_key

FAKE = [sys.executable, str(Path(__file__).with_name('agents_fake_pi.py'))]


class _OpenRouter(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    seen, costs = [], []

    def do_POST(self):
        self.rfile.read(int(self.headers.get('Content-Length') or 0))
        self.seen.append((self.path, self.headers.get('Authorization')))
        usage = {'prompt_tokens': 7, 'completion_tokens': 1}
        cost = self.costs.pop(0)
        usage |= {} if cost is None else {'cost': cost}
        body = (f'data: {json.dumps({"choices": [], "usage": usage})}\n\ndata: [DONE]\n\n').encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class OnThisComputer(unittest.TestCase):
    def setUp(self):
        _OpenRouter.seen = []
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _OpenRouter)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = f'http://127.0.0.1:{server.server_address[1]}/api/v1'

    def one_turn(self, login, costs):
        _OpenRouter.costs = list(costs)
        sink = SimpleNamespace(step=lambda *a: None, live=lambda t: None, cancelled=lambda: False,
                               started=lambda h, p: None, waiting=lambda: False)  # fmt: skip
        before = set(proxy.TOKENS)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home:
            agent = {'workdir': home, 'instructions': '', 'model': 'qwen/qwen3.7-flash',
                     'effort': '', 'tools': ['read'], 'sandbox': False}  # fmt: skip
            got = turn.run(agent, 'priced', login, Pi(FAKE), home, sink)
        self.assertEqual(set(proxy.TOKENS), before, 'the turn revoked its token')
        return got

    def test_pi_dials_the_pass_through_and_the_turn_costs_what_the_answers_say(self):
        login = from_key('openrouter', 'sk-or-own', self.base)
        status, _, error, usage = self.one_turn(login, [0.002, 0.0005])
        self.assertEqual((status, error), ('done', None))
        self.assertAlmostEqual(usage['cost'], 0.0025)
        self.assertEqual(usage['cost_source'], 'vendor')
        self.assertEqual(_OpenRouter.seen, [('/api/v1/chat/completions', 'Bearer sk-or-own')] * 2)

    def test_it_forwards_to_the_base_models_json_names_not_openrouter(self):
        # A login already pointed elsewhere by its models.json (a proxy, a relay) and no
        # `base_url`: the pass-through forwards there, with the key it holds -- never to
        # openrouter.ai with a token only the first hop knows.
        models = json.dumps({'providers': {'openrouter': {'baseUrl': self.base}}})
        login = Login('pi', 'openrouter', {'OPENROUTER_API_KEY': 'tok-first-hop'},
                      {'models.json': models})  # fmt: skip
        usage = self.one_turn(login, [0.001, 0.002])[3]
        self.assertAlmostEqual(usage['cost'], 0.003)
        self.assertEqual(
            _OpenRouter.seen, [('/api/v1/chat/completions', 'Bearer tok-first-hop')] * 2
        )

    def test_an_answer_with_no_price_leaves_the_turn_unpriced(self):
        usage = self.one_turn(from_key('openrouter', 'vmp_pass', self.base), [0.002, None])[3]
        self.assertIsNone(usage['cost'])
        self.assertNotIn('cost_source', usage)
        self.assertEqual({a for _, a in _OpenRouter.seen}, {'Bearer vmp_pass'})

    def test_another_provider_is_never_tapped(self):
        before = set(proxy.TOKENS)
        sink = SimpleNamespace(step=lambda *a: None, live=lambda t: None, cancelled=lambda: False,
                               started=lambda h, p: None, waiting=lambda: False)  # fmt: skip
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home, \
                patch.object(proxy, 'register', side_effect=AssertionError('tapped')):  # fmt: skip
            agent = {'workdir': home, 'instructions': '', 'model': 'gemini-x', 'effort': '',
                     'tools': ['read'], 'sandbox': False}  # fmt: skip
            usage = turn.run(agent, 'read', from_key('google', 'AIza'), Pi(FAKE), home, sink)[3]
        self.assertNotIn('cost_source', usage)
        self.assertEqual(set(proxy.TOKENS), before)


class Rt:
    name, bin = 'docker', 'docker'


class InTheSandbox(unittest.TestCase):
    def open(self, login):
        with patch.object(sandbox, 'runtime', return_value=Rt()), \
                patch.object(sandbox, 'has_image', return_value=True), \
                patch.object(sandbox, 'relay', return_value='varic-agents-net'):  # fmt: skip
            box = sandbox.open_box(login)
        self.addCleanup(box.close)
        return box

    def test_an_openrouter_box_token_tallies_and_another_vendors_does_not(self):
        self.assertIn(self.open(Login('pi', 'openrouter', {'OPENROUTER_API_KEY': 'k' * 20})).token,
                      proxy.TALLIES)  # fmt: skip
        self.assertNotIn(self.open(Login('pi', 'google', {'GEMINI_API_KEY': 'k' * 20})).token,
                         proxy.TALLIES)  # fmt: skip


if __name__ == '__main__':
    unittest.main()
