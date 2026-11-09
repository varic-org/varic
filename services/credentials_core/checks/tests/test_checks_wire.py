"""The safety and fidelity pieces under the checks: the pin, no env proxy, the stream reader,
redaction, and pi's exact request at pi's exact address.

Run from services/:
    python -m unittest credentials_core.checks.tests.test_checks_wire -v
"""

import base64
import json
import time
import unittest
from unittest import mock

import httpx

from credentials_core import bounded, bounded_sse, urlguard
from credentials_core.checks import Ctx, c_agent, plain, redact
from credentials_core.checks.fake_servers_harness import KEY, FakeServer, serving


def _recording(response):
    seen = []

    def handler(request):
        seen.append(request)
        return response(request) if callable(response) else response

    return handler, seen


class ThePin(unittest.TestCase):
    def test_a_pinned_run_dials_the_judged_address_with_the_name_kept(self):
        handler, seen = _recording(httpx.Response(200, json={}))
        with serving(handler), bounded.pinned('gpu.acme.example', '93.184.216.34'):
            bounded.get('https://gpu.acme.example:8443/v1/models', {}, bounded.deadline(5))
        req = seen[0]
        self.assertEqual(req.url.host, '93.184.216.34')
        self.assertEqual(req.url.port, 8443)
        self.assertEqual(req.headers['host'], 'gpu.acme.example:8443')
        self.assertEqual(req.extensions['sni_hostname'], 'gpu.acme.example')

    def test_another_host_and_no_pin_go_as_given(self):
        for pin in (('other.example', '93.184.216.34'), None):
            with self.subTest(pin=pin):
                url, headers, ext = (
                    bounded.dial('https://gpu.acme.example/v1', {})
                    if pin is None
                    else _pinned_dial(pin, 'https://gpu.acme.example/v1')
                )
                self.assertEqual((url, ext), ('https://gpu.acme.example/v1', {}))

    def test_an_ipv6_pin_is_bracketed(self):
        url, _, _ = _pinned_dial(('h.example', '2001:db8::1'), 'https://h.example/v1')
        self.assertEqual(url, 'https://[2001:db8::1]/v1')

    def test_a_cloud_run_reads_no_proxy_from_the_environment_and_a_local_one_does(self):
        with mock.patch('httpx.Client') as client:
            with bounded.cloud():
                bounded.client(None)
            self.assertIs(client.call_args.kwargs['trust_env'], False)
            bounded.client(None)
            self.assertIs(client.call_args.kwargs['trust_env'], True)
        self.assertIs(client.call_args.kwargs['follow_redirects'], False)

    def test_the_cloud_judgement_names_the_addresses_to_pin(self):
        infos = [(None, None, None, None, ('93.184.216.34', 443))]
        with mock.patch('socket.getaddrinfo', return_value=infos):
            refusal, addresses = urlguard.judge('https://gpu.acme.example', private_ok=False)
        self.assertIsNone(refusal)
        self.assertEqual(
            urlguard.pin_for('https://gpu.acme.example', addresses),
            ('gpu.acme.example', '93.184.216.34'),
        )
        self.assertIsNone(urlguard.pin_for('https://93.184.216.34', addresses))
        self.assertIsNone(urlguard.pin_for('http://localhost:11434', ()))

    def test_a_cloud_run_pins_every_request(self):
        infos = [(None, None, None, None, ('93.184.216.34', 443))]
        fake = FakeServer()
        hosts = []

        def handler(request):
            hosts.append(request.url.host)
            return fake(request)

        with mock.patch('socket.getaddrinfo', return_value=infos), serving(handler):
            from credentials_core import checks

            checks.run(Ctx('https://gpu.acme.example', '', private_ok=False, kit=plain()))
        self.assertGreater(len(hosts), 20)
        self.assertEqual(set(hosts), {'93.184.216.34'})


def _pinned_dial(pin, url):
    with bounded.pinned(*pin):
        return bounded.dial(url, {})


class TheStreamReader(unittest.TestCase):
    def _sse(self, lines, **kw):
        body = ''.join(f'data: {x}\n\n' for x in lines).encode()
        response = httpx.Response(200, headers={'content-type': 'text/event-stream'}, content=body)
        with serving(lambda r: response):
            return bounded_sse.stream_post('http://x/v1', {}, {}, bounded.deadline(5), **kw)

    def test_events_are_parsed_in_order(self):
        s = self._sse(['{"a": 1}', '{"a": 2}', '[DONE]'])
        self.assertEqual(s.events, ({'a': 1}, {'a': 2}, '[DONE]'))
        self.assertIsNotNone(s.first_s)
        self.assertFalse(s.stopped)

    def test_it_hangs_up_after_n_events(self):
        s = self._sse([f'{{"n": {i}}}' for i in range(50)], stop_after=3)
        self.assertEqual(len(s.events), 3)
        self.assertTrue(s.stopped)

    def test_a_body_that_is_not_a_stream_comes_back_whole(self):
        response = httpx.Response(400, json={'error': 'no'})
        with serving(lambda r: response):
            s = bounded_sse.stream_post('http://x/v1', {}, {}, bounded.deadline(5))
        self.assertEqual((s.status, s.events), (400, ()))
        self.assertIn(b'no', s.body)

    def test_too_many_events_is_too_large(self):
        with mock.patch.object(bounded_sse, 'MAX_EVENTS', 5), self.assertRaises(bounded.TooLarge):
            self._sse(['{}'] * 10)

    def test_a_spent_clock_raises(self):
        with self.assertRaises(bounded.OutOfTime):
            bounded_sse.stream_post('http://x/v1', {}, {}, time.monotonic() - 1)


class Redaction(unittest.TestCase):
    def test_the_key_and_its_encodings_are_hidden(self):
        secret = 'my-server-key-123456'
        for form in (secret, base64.b64encode(secret.encode()).decode(), 'my-server-key-123456'):
            self.assertNotIn(secret, redact.excerpt(f'echo {form}', [secret]))
        self.assertIn('[hidden]', redact.excerpt(f'x {secret} y', [secret]))

    def test_credential_shapes_and_key_named_fields_are_hidden(self):
        text = redact.excerpt({'api_key': 'abc', 'note': 'Bearer abcdefghijklmnopqrstuvwxyz'})
        self.assertNotIn('abc"', text)
        self.assertNotIn('abcdefghijkl', text)
        self.assertIn('[hidden]', text)

    def test_a_key_with_json_escaped_characters_is_hidden_inside_a_structure(self):
        secret = 'k/ey"with\\odd-chars'
        out = redact.excerpt({'text': f'you sent {secret}'}, [secret])
        self.assertNotIn('odd-chars', out)
        self.assertIn('[hidden]', out)

    def test_a_non_ascii_key_is_hidden_in_every_json_spelling(self):
        secret = 'clé-é"/x'
        import json as _json

        for shown in (_json.dumps(secret), _json.dumps(secret, ensure_ascii=False), secret):
            with self.subTest(shown=shown):
                self.assertNotIn(
                    'x', redact.scrub(f'got {shown} back', [secret]).replace('got', '')
                )

    def test_upper_url_html_and_slash_escaped_spellings_are_hidden(self):
        import html as _html
        from urllib.parse import quote as _quote

        secret = 'sk/abc&def"ghi'
        url = _quote(secret, safe='')
        for shown in (secret.upper(), url, url.lower(), _html.escape(secret),
                      secret.replace('/', '\\/')):  # fmt: skip
            with self.subTest(shown=shown):
                self.assertEqual(redact.scrub(f'[{shown}]', [secret]), '[[hidden]]')

    def test_a_short_key_is_hidden_where_it_stands_alone(self):
        self.assertEqual(redact.scrub('key: abc, cabcd', ['abc']), 'key: [hidden], cabcd')

    def test_any_bearer_value_is_hidden_however_short(self):
        self.assertNotIn('abc1', redact.excerpt('Authorization: Bearer abc1'))

    def test_it_is_capped(self):
        out = redact.excerpt('x' * 5000)
        self.assertEqual(len(out), redact.CAP + len(redact.CUT))
        self.assertTrue(out.endswith('…(cut)'))


class TheRefusalNamesTheModel(unittest.TestCase):
    def test_by_its_clean_id(self):
        from credentials_core.checks import readiness

        said = readiness.refusal({}, ' endpoint/qwen3:8b ')
        self.assertTrue(said.startswith("qwen3:8b hasn't passed"), said)


class CachedPromptTokens(unittest.TestCase):
    def test_a_cache_hit_still_counts_the_whole_prompt(self):
        from credentials_core.checks import wireshape

        messages = {'input_tokens': 12, 'cache_read_input_tokens': 9000}
        self.assertEqual(wireshape.prompt_in(messages, chat=False), 9012)
        chat = {'prompt_tokens': 12, 'prompt_tokens_details': {'cached_tokens': 9000}}
        self.assertEqual(wireshape.prompt_in(chat, chat=True), 9000)
        self.assertEqual(wireshape.prompt_in({'prompt_tokens': 9100}, chat=True), 9100)


class PisRequest(unittest.TestCase):
    def test_it_goes_where_pi_goes_with_what_pi_sends(self):
        fake = FakeServer(key=KEY)
        seen = []

        def handler(request):
            seen.append(request)
            return fake(request)

        ctx = Ctx('http://box:11434/v1', KEY, private_ok=True, kit=plain())
        ctx.model, ctx.wire = 'qwen3:8b', 'chat-completions'
        with serving(handler):
            result = c_agent.agent_path(ctx)
        self.assertEqual(result.status, 'passed', result.reason)
        req = seen[0]
        self.assertEqual(str(req.url), 'http://box:11434/v1/chat/completions')
        self.assertEqual(req.headers['authorization'], f'Bearer {KEY}')
        self.assertNotIn('x-api-key', req.headers)
        body = json.loads(req.content)
        self.assertEqual(body['model'], 'qwen3:8b')
        self.assertIs(body['stream'], True)
        self.assertEqual(body['stream_options'], {'include_usage': True})
        self.assertIs(body['store'], False)
        self.assertIn('max_completion_tokens', body)
        self.assertNotIn('max_tokens', body)
        self.assertEqual(
            [t['function']['name'] for t in body['tools']], ['read', 'bash', 'edit', 'write']
        )

    def test_on_a_messages_server_it_goes_where_pi_goes_with_what_pi_sends(self):
        fake, seen = FakeServer(key=KEY, chat=False), []

        def handler(request):
            seen.append(request)
            return fake(request)

        ctx = Ctx('http://box:11434/v1', KEY, private_ok=True, kit=plain())
        ctx.model, ctx.wire = 'qwen3:8b', 'messages'
        with serving(handler):
            result = c_agent.agent_path(ctx)
        self.assertEqual(result.status, 'passed', result.reason)
        req = seen[0]
        # The Anthropic SDK pi builds joins `/v1/messages` onto a version-less base.
        self.assertEqual(str(req.url), 'http://box:11434/v1/messages')
        self.assertEqual(req.headers['x-api-key'], KEY)
        self.assertNotIn('authorization', req.headers)
        self.assertEqual(req.headers['anthropic-version'], '2023-06-01')
        body = json.loads(req.content)
        self.assertEqual((body['model'], body['stream']), ('qwen3:8b', True))
        self.assertEqual([t['name'] for t in body['tools']], ['read', 'bash', 'edit', 'write'])

    def test_each_fixture_is_pis_own_and_names_no_local_path(self):
        for wire, path in (('chat-completions', '/chat/completions'), ('messages', '/v1/messages')):
            with self.subTest(wire=wire):
                pi = plain().pi[wire]
                self.assertEqual(pi['pi_version'], '1.0.2')
                self.assertEqual(pi['path'], path)
                self.assertNotIn('/Users/', json.dumps(pi))
                self.assertNotIn('/private/', json.dumps(pi))


if __name__ == '__main__':
    unittest.main()
