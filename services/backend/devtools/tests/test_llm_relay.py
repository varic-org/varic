"""The box relay carries Gemini and the project's own server too (R435): a box job holds a
job token, never the key, and for its own server not even the address.

  * Gemini: the token in `x-goog-api-key` becomes the project's key, and usage is recorded;
  * the project's own server: the call reaches the address the project stored, with its key,
    dialled at the IP Varic judged; a private or loopback address is refused on hosted, and
    a keyless server gets no auth header at all. Only a model that passed Test server there
    runs; the box's query string never reaches it, a redirect is never passed on, and one
    call ends at a byte cap;
  * an agent turn spends the workspace's agent key when the project holds none;
  * every paid call counts against the job's spend cap: OpenRouter at the cost it returns
    (or the catalog rate under its `vendor/` prefix), an unknown model at the dearest rate.

Run: infra/scripts/backend_tests.sh devtools.tests.test_llm_relay
"""

import json
import socket
from unittest import mock

import httpx

from boxlink import llm_proxy
from devtools import llm_tokens
from devtools.models import (
    HostWork,
    JobLlmToken,
    LlmProxyUsage,
    ProjectCredential,
    WorkspaceCredential,
)

from . import test_llm_proxy as base

GEMINI = (
    b'data: {"candidates":[{"content":{"parts":[{"text":"hi"}]}}],'
    b'"usageMetadata":{"promptTokenCount":20,"candidatesTokenCount":5},'
    b'"modelVersion":"gemini-4-hydrogen"}\n\n'
)
PUBLIC_IP = '93.184.216.34'
PASSED = {'v': 2, 'models': {'m': {'verdict': 'ready'}}}


def _resolves_to(ip):
    return mock.patch.object(
        socket, 'getaddrinfo', return_value=[(socket.AF_INET, 1, 6, '', (ip, 443))]
    )


class RelayTest(base.LlmProxyTestCase):
    def setUp(self):
        super().setUp()
        cred = ProjectCredential.objects.get(project=self.project)
        cred.extra_provider_keys = {**cred.extra_provider_keys, 'google': 'zz-google-real'}
        cred.endpoint = {
            'base_url': 'https://gpu.acme.example/v1',
            'auth_token': 'zz-own-key',
            'checks': PASSED,
        }
        cred.save()
        self.token = llm_tokens.mint(self.work, ['google', 'endpoint'])

    def post(self, path, model='m', **headers):
        return self.http.post(path, headers=headers, content=json.dumps({'model': model}))

    def own(self, path='/llm/endpoint/v1/chat/completions', **kw):
        with _resolves_to(PUBLIC_IP):
            return self.post(path, authorization=f'Bearer {self.token}', **kw)

    def test_gemini_runs_on_the_projects_key_and_is_recorded(self):
        self.reply = lambda r: httpx.Response(
            200, headers={'content-type': 'text/event-stream'}, content=base.chunks([GEMINI])
        )
        res = self.post(
            '/llm/google/v1beta/models/gemini-4-hydrogen:streamGenerateContent?alt=sse',
            **{'x-goog-api-key': self.token},
        )
        self.assertEqual(res.status_code, 200, res.text)
        sent = self.seen[-1]
        self.assertEqual(sent.headers['x-goog-api-key'], 'zz-google-real')
        self.assertIn('alt=sse', str(sent.url))
        row = LlmProxyUsage.objects.get()
        self.assertEqual(
            (row.model, row.input_tokens, row.output_tokens), ('gemini-4-hydrogen', 20, 5)
        )

    def test_a_google_path_outside_inference_never_leaves(self):
        res = self.post('/llm/google/v1beta/files', **{'x-goog-api-key': self.token})
        self.assertEqual(res.status_code, 404)
        self.assertEqual(self.seen, [])

    def test_the_own_server_is_dialled_at_the_judged_ip_with_its_stored_key(self):
        self.reply = lambda r: base.json_reply(200, {'choices': [], 'usage': {'prompt_tokens': 3}})
        with _resolves_to(PUBLIC_IP):
            res = self.post(
                '/llm/endpoint/v1/chat/completions', authorization=f'Bearer {self.token}'
            )
        self.assertEqual(res.status_code, 200, res.text)
        sent = self.seen[-1]
        self.assertEqual(sent.url.host, PUBLIC_IP)
        self.assertEqual(sent.url.path, '/v1/chat/completions')
        self.assertEqual(sent.headers['host'], 'gpu.acme.example')
        self.assertEqual(sent.headers['authorization'], 'Bearer zz-own-key')
        self.assertNotIn('x-api-key', sent.headers)  # some servers refuse a key sent twice
        self.assertNotIn(self.token, json.dumps(dict(sent.headers)))

    def test_the_own_servers_messages_route_gets_its_key_once_in_x_api_key(self):
        self.reply = lambda r: base.json_reply(200, {'content': [], 'usage': {}})
        with _resolves_to(PUBLIC_IP):
            res = self.post('/llm/endpoint/v1/messages', **{'x-api-key': self.token})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(self.seen[-1].headers['x-api-key'], 'zz-own-key')
        self.assertNotIn('authorization', self.seen[-1].headers)

    def test_a_private_or_loopback_server_is_refused_and_never_dialled(self):
        cred = ProjectCredential.objects.get(project=self.project)
        for url, ip in (('https://gpu.acme.example', '10.0.0.5'), ('https://127.0.0.1:11434', '')):
            cred.endpoint = {'base_url': url, 'auth_token': '', 'checks': PASSED}
            cred.save()
            with self.subTest(url=url), _resolves_to(ip or '127.0.0.1'):
                res = self.post('/llm/endpoint/v1/messages', **{'x-api-key': self.token})
                self.assertEqual(res.status_code, 400, res.text)
        self.assertEqual(self.seen, [])

    def test_a_keyless_server_is_sent_no_auth_header(self):
        cred = ProjectCredential.objects.get(project=self.project)
        cred.endpoint = {'base_url': 'https://gpu.acme.example', 'auth_token': '', 'checks': PASSED}
        cred.save()
        self.reply = lambda r: base.json_reply(200, {'content': [], 'usage': {}})
        with _resolves_to(PUBLIC_IP):
            res = self.post('/llm/endpoint/v1/messages', **{'x-api-key': self.token})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertNotIn('authorization', self.seen[-1].headers)
        self.assertNotIn('x-api-key', self.seen[-1].headers)

    def test_a_model_that_has_not_passed_test_server_never_reaches_it(self):
        for model in ('qwen3:8b', ''):
            with self.subTest(model=model):
                self.assertEqual(self.own(model=model).status_code, 400)
        self.assertEqual(self.seen, [])

    def test_the_boxs_query_string_never_reaches_the_server(self):
        self.reply = lambda r: base.json_reply(200, {'choices': []})
        self.own('/llm/endpoint/v1/chat/completions?url=http://169.254.169.254/')
        self.assertEqual(self.seen[-1].url.query, b'')

    def test_a_redirect_from_the_server_is_a_502_and_its_target_stays_with_varic(self):
        self.reply = lambda r: httpx.Response(302, headers={'location': 'http://10.0.0.5/'})
        res = self.own()
        self.assertEqual(res.status_code, 502)
        self.assertNotIn('10.0.0.5', res.text + json.dumps(dict(res.headers)))

    def test_one_call_to_the_server_ends_at_the_byte_cap(self):
        self.reply = lambda r: httpx.Response(
            200, headers={'content-type': 'text/event-stream'}, content=base.chunks([b'x' * 8] * 4)
        )
        with mock.patch.object(llm_proxy, 'OWN_MAX_BYTES', 16):
            res = self.own()
        self.assertEqual(res.content, b'x' * 16)

    def test_an_agent_turn_spends_the_workspaces_agent_key(self):
        cred = ProjectCredential.objects.get(project=self.project)
        cred.extra_provider_keys = {}
        cred.save()
        ws_row, _ = WorkspaceCredential.objects.get_or_create(
            workspace_id=self.project.workspace_id
        )
        ws_row.extra_provider_keys = {'google': 'zz-ws-google'}
        ws_row.save()
        HostWork.objects.filter(pk=self.work.pk).update(kind=HostWork.Kind.AGENTS)
        self.reply = lambda r: httpx.Response(
            200, headers={'content-type': 'text/event-stream'}, content=base.chunks([GEMINI])
        )
        res = self.post(
            '/llm/google/v1beta/models/gemini-4-hydrogen:streamGenerateContent',
            **{'x-goog-api-key': self.token},
        )
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(self.seen[-1].headers['x-goog-api-key'], 'zz-ws-google')


def _openrouter(model, usage):
    return (
        b'data: {"choices":[{"delta":{"content":"hi"}}],"model":"' + model.encode() + b'"}\n\n'
        b'data: {"choices":[],"model":"' + model.encode() + b'","usage":'
        + json.dumps(usage).encode() + b'}\n\ndata: [DONE]\n\n'
    )  # fmt: skip


class SpendCapTest(base.LlmProxyTestCase):
    """Every paid call counts against the job's cap -- OpenRouter's vendor-prefixed ids, which
    the catalog has no row for, and a model the catalog does not know at all."""

    def setUp(self):
        super().setUp()
        cred = ProjectCredential.objects.get(project=self.project)
        cred.extra_provider_keys = {**cred.extra_provider_keys, 'openrouter': 'sk-or-real'}
        cred.save()
        self.token = llm_tokens.mint(self.work, ['anthropic', 'openrouter'])

    def openrouter(self, model, usage):
        self.reply = lambda r: httpx.Response(
            200,
            headers={'content-type': 'text/event-stream'},
            content=base.chunks([_openrouter(model, usage)]),
        )
        return self.http.post(
            '/llm/openrouter/v1/chat/completions',
            headers={'authorization': f'Bearer {self.token}'},
            content=json.dumps({'model': model, 'stream': True}),
        )

    def capped(self, usd):
        JobLlmToken.objects.filter(host_work=self.work).update(spend_cap_usd=usd)

    def test_openrouter_is_asked_for_its_cost_and_the_cost_it_returns_is_recorded(self):
        usage = {'prompt_tokens': 40, 'completion_tokens': 9, 'cost': 0.0123}
        self.assertEqual(self.openrouter('anthropic/claude-opus-5.5', usage).status_code, 200)
        self.assertEqual(json.loads(self.seen[-1].content)['usage'], {'include': True})
        row = LlmProxyUsage.objects.get()
        self.assertEqual((row.input_tokens, row.output_tokens), (40, 9))
        self.assertEqual(float(row.cost_usd), 0.0123)

    def test_a_streamed_chat_call_is_asked_for_its_usage(self):
        self.openrouter('openai/gpt-6-luna', {'prompt_tokens': 1, 'completion_tokens': 1})
        self.assertEqual(
            json.loads(self.seen[-1].content)['stream_options'], {'include_usage': True}
        )

    def test_an_openrouter_id_without_a_returned_cost_prices_at_the_catalog_rate(self):
        self.openrouter('openai/gpt-6-luna', {'prompt_tokens': 1000, 'completion_tokens': 100})
        # luna: 1000 x $0.10 + 100 x $0.50 per MTok
        self.assertEqual(float(LlmProxyUsage.objects.get().cost_usd), 150 / 1_000_000)

    def test_openrouter_spend_trips_the_cap(self):
        self.capped('0.01')
        usage = {'prompt_tokens': 40, 'completion_tokens': 9, 'cost': 0.0123}
        self.assertEqual(self.openrouter('anthropic/claude-opus-5.5', usage).status_code, 200)
        got = self.openrouter('anthropic/claude-opus-5.5', usage)
        self.assertEqual(got.status_code, 403)
        self.assertIn('spend cap', got.json()['error']['message'])
        self.assertEqual(len(self.seen), 1)

    def test_an_unpriced_paid_call_still_counts_against_the_cap(self):
        self.capped('0.001')
        usage = {'prompt_tokens': 1000, 'completion_tokens': 100}
        self.assertEqual(self.openrouter('someone/brand-new-model', usage).status_code, 200)
        self.assertIsNone(LlmProxyUsage.objects.get().cost_usd)
        self.assertEqual(self.openrouter('someone/brand-new-model', usage).status_code, 403)
        self.assertEqual(len(self.seen), 1)
