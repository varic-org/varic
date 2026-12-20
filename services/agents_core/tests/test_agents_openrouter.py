"""An agent on OpenRouter runs every model on one wire: Chat Completions at a `…/v1` base.

Run from services/:
    python -m unittest agents_core.tests.test_agents_openrouter -v
    VARIC_PI_BIN=/path/to/pi python -m unittest agents_core.tests.test_agents_openrouter -v

pi 1.0.2's own OpenRouter list puts `anthropic/*` on the Messages API (`…/api/v1/v1/messages`),
which only OpenRouter itself answers: Varic's relay serves `/llm/openrouter/v1/chat/completions`
and nothing else, so those models 404'd on a worker. A model listed in models.json under pi's
own `openrouter` provider with `api: openai-completions` goes to `<base>/chat/completions`
whatever its id -- proved against the real pi 1.0.2 and the recording stub below on 2026-12-05
(`ThePinnedPiOnARecordingStub`, which runs wherever a pi is installed).
"""

import http.server
import json
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from agents_core import proxy, sandbox, turn
from agents_core.harnesses import Pi
from agents_core.login import OPENROUTER, endpoint, from_key

KEY = 'sk-or-v1-real-secret-key'
RELAY = 'https://varic.example/llm/openrouter/v1'
CLAUDE = 'anthropic/claude-sonnet-4.5'
IDS = (CLAUDE, 'meta-llama/llama-3.3-70b-instruct:free', 'acme-labs/newer-than-this-pi')


def agent(model, **more):
    return {'model': model, 'instructions': '', 'effort': '', 'tools': ['read'], **more}


def spawn(login, model, **more):
    """(argv, env, the openrouter entry pi reads) for one turn."""
    with tempfile.TemporaryDirectory() as home:
        pi = Pi(['pi'])
        args, env = pi.spawn_args(agent(model, **more), login, home)
        text = Path(home, 'models.json').read_text()
        pi.cleanup(home)
        assert not Path(home, 'models.json').exists(), 'models.json outlived the turn'
    return args, env, json.loads(text)['providers']['openrouter'], text


class EveryModelIsOnChatCompletions(unittest.TestCase):
    def test_on_this_computer_it_dials_openrouter_itself(self):
        for model in IDS:
            with self.subTest(model=model):
                args, env, entry, text = spawn(from_key('openrouter', KEY), model)
                self.assertEqual(OPENROUTER, 'https://openrouter.ai/api/v1')
                self.assertEqual(entry, {'baseUrl': OPENROUTER,
                                         'models': [{'id': model, 'api': 'openai-completions'}]})  # fmt: skip
                self.assertEqual(args[args.index('--provider') + 1], 'openrouter')
                self.assertEqual(args[args.index('--model') + 1], model)
                self.assertEqual(env['OPENROUTER_API_KEY'], KEY)
                self.assertNotIn(KEY, json.dumps(args) + text)

    def test_off_this_computer_it_dials_the_relay_on_a_job_token(self):
        for model in IDS:
            with self.subTest(model=model):
                _, env, entry, _ = spawn(from_key('openrouter', 'vjt_job', RELAY), model)
                self.assertEqual(entry, {'baseUrl': RELAY,
                                         'models': [{'id': model, 'api': 'openai-completions'}]})  # fmt: skip
                self.assertEqual(env['OPENROUTER_API_KEY'], 'vjt_job')

    def test_an_effort_does_not_mark_the_model_as_one_that_thinks(self):
        # pi would send `reasoning` to a model it was told thinks; nothing here knows which do.
        _, _, entry, _ = spawn(from_key('openrouter', KEY), CLAUDE, effort='high')
        self.assertEqual(entry['models'], [{'id': CLAUDE, 'api': 'openai-completions'}])
        with tempfile.TemporaryDirectory() as home:
            Pi(['pi']).spawn_args(
                agent('m', effort='high'), endpoint('http://box:1', 'k', 'm'), home
            )
            own = json.loads(Path(home, 'models.json').read_text())['providers']['endpoint']
        self.assertEqual(own['models'], [{'id': 'm', 'reasoning': True}])

    def test_another_pi_vendor_keeps_pis_own_list(self):
        with tempfile.TemporaryDirectory() as home:
            Pi(['pi']).spawn_args(agent('gemini-x'), from_key('google', 'AIzaKEY'), home)
            self.assertFalse(Path(home, 'models.json').exists())


class Rt:
    bin, name = 'docker', 'docker'


class InTheSandbox(unittest.TestCase):
    def open(self, login, internet=True, on_box=False):
        with patch.object(sandbox, 'runtime', return_value=Rt()), \
                patch.object(sandbox, 'has_image', return_value=True), \
                patch.object(sandbox, 'ON_BOX', on_box), \
                patch.object(sandbox, 'relay', side_effect=lambda rt, tag, on: sandbox.relay_names(on)[0]):  # fmt: skip
            box = sandbox.open_box(login, internet, required=True)
        self.addCleanup(box.close)
        return box

    def test_pi_dials_only_the_proxy_which_forwards_to_openrouters_chat_completions(self):
        box = self.open(from_key('openrouter', KEY))
        _, env, entry, text = spawn(box.login, CLAUDE)
        self.assertEqual(entry, {'baseUrl': box.url,
                                 'models': [{'id': CLAUDE, 'api': 'openai-completions'}]})  # fmt: skip
        self.assertTrue(box.url.startswith('http://varic-proxy:8080/'))
        self.assertEqual(env['OPENROUTER_API_KEY'], box.token)
        self.assertNotIn(KEY, json.dumps([env, text]))
        upstream, auth = proxy.TOKENS[box.token]
        self.assertEqual(auth, {'Authorization': f'Bearer {KEY}'})
        self.assertEqual(proxy._join(upstream, 'chat/completions'),
                         'https://openrouter.ai/api/v1/chat/completions')  # fmt: skip

    def test_on_a_worker_the_proxy_forwards_to_the_relay_and_never_to_openrouter(self):
        box = self.open(from_key('openrouter', 'vjt_job', RELAY), on_box=True)
        upstream, auth = proxy.TOKENS[box.token]
        self.assertEqual(auth, {'Authorization': 'Bearer vjt_job'})
        self.assertEqual(proxy._join(upstream, 'chat/completions'), f'{RELAY}/chat/completions')
        self.assertNotIn('openrouter.ai', json.dumps([upstream, box.login.files, box.login.env]))

    def test_with_the_network_off_the_box_has_no_way_out_but_the_proxy(self):
        box = self.open(from_key('openrouter', KEY), internet=False)
        self.assertEqual(box.egress(), [])
        self.assertEqual(box.network, sandbox.relay_names(False)[0])
        self.assertIn('EGRESS=0', sandbox.RELAY_JS % ('1', 0, sandbox.RELAY_PORT))


#: What pi 1.0.2 printed for a Chat Completions reply through an `openrouter` entry as above
#: (recorded from the stub run, 2026-12-05): tokens from the reply, a cost table of zeros.
MESSAGE_END = {'type': 'message_end', 'message': {
    'role': 'assistant', 'api': 'openai-completions', 'provider': 'openrouter', 'model': CLAUDE,
    'content': [{'type': 'text', 'text': 'pong'}], 'stopReason': 'stop',
    'usage': {'input': 7, 'output': 1, 'cacheRead': 0, 'cacheWrite': 0, 'reasoning': 0,
              'totalTokens': 8,
              'cost': {'input': 0, 'output': 0, 'cacheRead': 0, 'cacheWrite': 0, 'total': 0}}}}  # fmt: skip


class Usage(unittest.TestCase):
    def test_tokens_are_read_and_pi_states_no_price(self):
        self.assertEqual(Pi().usage(MESSAGE_END), {'input': 7, 'cached': 0, 'output': 1, 'cost': 0})
        self.assertEqual(Pi().model(MESSAGE_END), CLAUDE)

    def test_a_reply_with_no_cost_at_all_is_still_counted(self):
        for cost in ({}, {'cost': None}, {'cost': {}}, {'cost': {'total': None}}):
            with self.subTest(cost=cost):
                usage = {k: v for k, v in MESSAGE_END['message']['usage'].items() if k != 'cost'}
                e = {**MESSAGE_END, 'message': {**MESSAGE_END['message'], 'usage': usage | cost}}
                got = Pi().usage(e)
                self.assertEqual((got['input'], got['output']), (7, 1))
                self.assertFalse(got['cost'])


class _Stub(http.server.BaseHTTPRequestHandler):
    """OpenRouter as far as a turn goes: it serves `…/chat/completions` and 404s the rest."""

    protocol_version = 'HTTP/1.1'
    seen, extra = [], []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
        self.seen.append((self.path, self.headers.get('Authorization'), body.get('model')))
        self.extra.append(sorted(set(body) & {'reasoning', 'reasoning_effort', 'thinking'}))
        ok = self.path.endswith('/chat/completions')
        chunks = [{'choices': [{'index': 0, 'delta': {'role': 'assistant', 'content': 'pong'}}]},
                  {'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'stop'}]},
                  {'choices': [], 'usage': {'prompt_tokens': 7, 'completion_tokens': 1,
                                            'total_tokens': 8, 'cost': 0.00001}}]  # fmt: skip
        out = ''.join(f'data: {json.dumps({"id": "c", "model": body.get("model"), **c})}\n\n'
                      for c in chunks) + 'data: [DONE]\n\n'  # fmt: skip
        out = (out if ok else '{"error":{"message":"not found"}}').encode()
        self.send_response(200 if ok else 404)
        self.send_header('Content-Type', 'text/event-stream' if ok else 'application/json')
        self.send_header('Content-Length', str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


PI_BIN = shutil.which(os.environ.get('VARIC_PI_BIN') or 'pi')


@unittest.skipUnless(PI_BIN, 'no pi on this machine (VARIC_PI_BIN or PATH)')
class ThePinnedPiOnARecordingStub(unittest.TestCase):
    """The real CLI, one whole turn (`turn.run`), no network beyond loopback."""

    def setUp(self):
        _Stub.seen, _Stub.extra = [], []
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _Stub)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.stub = f'http://127.0.0.1:{server.server_address[1]}'

    def one_turn(self, login, model, effort=''):
        steps = []
        sink = SimpleNamespace(step=lambda k, n, p: steps.append((k, p)), live=lambda t: None,
                               cancelled=lambda: False, started=lambda h, p: None,
                               waiting=lambda: False)  # fmt: skip
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home, \
                patch.dict(os.environ, {'PI_OFFLINE': '1'}):  # fmt: skip
            given = agent(model, workdir=home, tools=[], sandbox=False, effort=effort)
            got = turn.run(given, 'Say pong.', login, Pi([PI_BIN]), home, sink, timeout=120)
        return got, steps

    def test_every_id_is_posted_to_chat_completions_on_the_relays_path(self):
        for model in IDS:
            with self.subTest(model=model):
                _Stub.seen = []
                login = from_key('openrouter', 'vjt_job', f'{self.stub}/llm/openrouter/v1')
                (status, final, error, usage), steps = self.one_turn(login, model)
                self.assertEqual((status, final, error), ('done', 'pong', None), steps)
                self.assertEqual(_Stub.seen, [('/llm/openrouter/v1/chat/completions',
                                               'Bearer vjt_job', model)])  # fmt: skip
                self.assertEqual((usage['input'], usage['output'], usage['model']), (7, 1, model))
                # pi states no price; the stub's answer does, tallied by the pass-through.
                self.assertEqual((usage['cost'], usage['cost_source']), (0.00001, 'vendor'))

    def test_through_the_sandboxes_proxy_the_real_key_is_swapped_in(self):
        # What a boxed pi does, without the container: the token as its key, the proxy as its base.
        upstream, auth, boxed = sandbox._plan(from_key('openrouter', KEY))
        self.assertEqual(upstream, OPENROUTER)
        token = proxy.register(f'{self.stub}/api/v1', auth)
        self.addCleanup(proxy.revoke, token)
        env, files = boxed(proxy.url(token, '127.0.0.1'), token)
        login = SimpleNamespace(harness='pi', provider='openrouter', env=env, files=files,
                                secrets=[token], base_url='')  # fmt: skip
        (status, final, error, _), steps = self.one_turn(login, CLAUDE, effort='high')
        self.assertEqual((status, final, error), ('done', 'pong', None), steps)
        self.assertEqual(_Stub.seen, [('/api/v1/chat/completions', f'Bearer {KEY}', CLAUDE)])
        self.assertEqual(_Stub.extra, [[]], 'an effort reached a model nothing says thinks')


if __name__ == '__main__':
    unittest.main()
