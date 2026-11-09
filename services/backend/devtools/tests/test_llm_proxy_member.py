"""A member's team pass at the LLM proxy: local work spends the TEAM key, never seeing it.

  * a `vmp_…` pass spends the workspace's key and leaves a usage row naming the member and
    no project;
  * a member who left the workspace is refused at once;
  * the rate bucket is the member's in that workspace, and a pass holds more open streams;
  * every vendor a team can hold a key for is carried: Google (its own header, any `key=`
    dropped), OpenRouter, and the team's model server behind the same address guard chat uses.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_llm_proxy_member
"""

import json
import os
from datetime import timedelta
from decimal import Decimal
from unittest import mock
from urllib.parse import urlsplit

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

import httpx
from django.contrib.auth.models import User
from django.test import TransactionTestCase
from django.utils import timezone
from starlette.testclient import TestClient

from boxlink import app as boxlink
from boxlink import llm_limits, llm_proxy
from credentials_core import ANTHROPIC
from devtools import llm_tokens
from devtools.credresolve import write_secret
from devtools.factories import workspace_for
from devtools.models import JobLlmToken, LlmProxyUsage, WorkspaceCredential, WorkspaceMembership

from .test_llm_proxy import SSE, FakeRedis, chunks, json_reply

VENDORS = ['anthropic', 'openai', 'google', 'openrouter', 'endpoint']


class MemberPassTestCase(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create(username='dev')
        self.ws = workspace_for(self.user)
        write_secret(None, ANTHROPIC, 'sk-ant-team', workspace=self.ws, owner=self.user)
        row, _ = WorkspaceCredential.objects.get_or_create(workspace=self.ws)
        row.extra_provider_keys = {
            'openai': 'sk-oa-team',
            'google': 'g-team',
            'openrouter': 'or-team',
        }
        # The team's server, its model `q` past Test server (D2): a relay call names it.
        row.endpoint = {'base_url': 'https://models.acme.test', 'auth_token': 'srv-team',
                        'models': ['q'], 'checks': {'v': 2, 'models': {'q': {'verdict': 'ready'}}}}  # fmt: skip
        row.save()
        self.token = llm_tokens.mint_member(self.user, self.ws, VENDORS)

        self.seen = []
        self.reply = lambda request: httpx.Response(
            200, headers={'content-type': 'text/event-stream'}, content=chunks(SSE)
        )

        def upstream(request):
            self.seen.append(request)
            return self.reply(request)

        llm_proxy.TRANSPORT = httpx.MockTransport(upstream)
        llm_proxy._http = {}
        self.redis = FakeRedis()
        self.buckets = []
        take = self.redis.eval

        async def eval_(script, numkeys, key, *args):
            if script != llm_limits._OPEN:
                self.buckets.append(key)
            return await take(script, numkeys, key, *args)

        self.redis.eval = eval_
        llm_limits._client = self.redis
        self.addCleanup(setattr, llm_proxy, 'TRANSPORT', None)
        self.addCleanup(setattr, llm_proxy, '_http', {})
        self.addCleanup(setattr, llm_limits, '_client', None)
        self.http = TestClient(boxlink.app)
        self.http.__enter__()
        self.addCleanup(self.http.__exit__, None, None, None)

    def messages(self, token=None):
        return self.http.post(
            '/llm/anthropic/v1/messages',
            headers={'x-api-key': token or self.token, 'anthropic-version': '2023-06-01'},
            content=json.dumps({'model': 'claude-haiku-4-5', 'stream': True}),
        )


class TestSpend(MemberPassTestCase):
    def test_a_pass_spends_the_team_key_and_records_the_member_not_a_project(self):
        got = self.messages()
        self.assertEqual(got.status_code, 200, got.content)
        self.assertEqual(self.seen[0].headers['x-api-key'], 'sk-ant-team')
        self.assertNotIn(self.token, str(self.seen[0].headers))
        row = LlmProxyUsage.objects.get()
        self.assertEqual((row.user_id, row.workspace_id), (self.user.id, self.ws.id))
        self.assertIsNone(row.project_id)
        self.assertIsNone(row.host_work_id)
        self.assertIsNone(row.agent_id)

    def test_a_member_who_left_is_refused(self):
        WorkspaceMembership.objects.filter(user=self.user).update(
            status=WorkspaceMembership.Status.SUSPENDED
        )
        got = self.messages()
        self.assertEqual(got.status_code, 401)
        self.assertEqual(self.seen, [])

    def test_the_cap_is_the_members_per_day_across_every_pass(self):
        first = JobLlmToken.objects.get()
        spend = dict(vendor='anthropic', path='v1/messages', status=200, cost_usd=Decimal('13'))
        old = LlmProxyUsage.objects.create(token=first, user=self.user, workspace=self.ws, **spend)
        LlmProxyUsage.objects.filter(pk=old.pk).update(
            created_at=timezone.now() - timedelta(days=2)
        )
        LlmProxyUsage.objects.create(token=first, user=self.user, workspace=self.ws, **spend)
        second = llm_tokens.mint_member(self.user, self.ws, VENDORS)
        self.assertEqual(self.messages(second).status_code, 200)  # 13 today, from the old pass
        LlmProxyUsage.objects.create(token=first, user=self.user, workspace=self.ws, **spend)
        got = self.messages(second)  # 26 today: a fresh pass does not reset it
        self.assertEqual(got.status_code, 403, got.content)
        self.assertEqual(len(self.seen), 1)

    def test_the_bucket_is_the_members_in_this_workspace(self):
        self.messages()
        self.assertEqual(self.buckets, [llm_limits.BUCKET.format(f'm{self.user.id}:w{self.ws.id}')])

    def test_a_pass_holds_more_open_streams_than_a_job(self):
        key = llm_limits.STREAMS.format(f'm{self.user.id}:w{self.ws.id}')
        self.redis.fill(key, llm_limits.STREAMS_PER_TOKEN)
        self.assertEqual(self.messages().status_code, 200)
        self.redis.fill(key, llm_limits.STREAMS_PER_MEMBER)
        self.assertEqual(self.messages().status_code, 429)


class TestVendors(MemberPassTestCase):
    def test_google_gets_its_own_header_and_no_key_in_the_query(self):
        self.reply = lambda r: json_reply(200, {'candidates': [], 'usageMetadata': {
            'promptTokenCount': 9, 'candidatesTokenCount': 3}, 'modelVersion': 'gemini-2.5-flash'})  # fmt: skip
        got = self.http.post(
            '/llm/google/v1beta/models/gemini-2.5-flash:generateContent?key=leak&alt=sse',
            headers={'x-goog-api-key': self.token},
            content=b'{}',
        )
        self.assertEqual(got.status_code, 200, got.content)
        (sent,) = self.seen
        self.assertEqual(
            str(sent.url),
            'https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash'
            ':generateContent?alt=sse',
        )
        self.assertEqual(sent.headers['x-goog-api-key'], 'g-team')
        row = LlmProxyUsage.objects.get()
        self.assertEqual(
            (row.model, row.input_tokens, row.output_tokens), ('gemini-2.5-flash', 9, 3)
        )

    def test_a_client_whose_base_ends_in_v1beta_reaches_the_same_url(self):
        # pi and Google's SDKs: base `<…>/llm/google/v1beta` + `/models/…`, and a base without
        # it, as the pass hands out, + `/models/…` too.
        self.reply = lambda r: json_reply(200, {'candidates': []})
        for path in ('v1beta/models/gemini-2.5-flash:streamGenerateContent',
                     'models/gemini-2.5-flash:streamGenerateContent'):  # fmt: skip
            got = self.http.post(
                f'/llm/google/{path}?alt=sse', headers={'x-goog-api-key': self.token}, content=b'{}'
            )
            self.assertEqual(got.status_code, 200, got.content)
        self.assertEqual(
            {str(r.url) for r in self.seen},
            {'https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash'
             ':streamGenerateContent?alt=sse'},
        )  # fmt: skip

    def test_a_google_path_outside_the_allowlist_is_404(self):
        got = self.http.post(
            '/llm/google/v1beta/files', headers={'x-goog-api-key': self.token}, content=b'{}'
        )
        self.assertEqual(got.status_code, 404)

    def test_openrouter_takes_a_bearer_token(self):
        self.reply = lambda r: json_reply(200, {'model': 'x', 'usage': {'prompt_tokens': 1}})
        got = self.http.post(
            '/llm/openrouter/v1/chat/completions',
            headers={'authorization': f'Bearer {self.token}'},
            content=b'{}',
        )
        self.assertEqual(got.status_code, 200, got.content)
        self.assertEqual(str(self.seen[0].url), 'https://openrouter.ai/api/v1/chat/completions')
        self.assertEqual(self.seen[0].headers['authorization'], 'Bearer or-team')

    @mock.patch(
        'credentials_core.urlguard.socket.getaddrinfo',
        return_value=[(2, 1, 6, '', ('93.184.216.34', 443))],
    )
    def test_the_team_model_server_gets_its_own_token(self, _dns):
        self.reply = lambda r: json_reply(200, {'model': 'q', 'usage': {'prompt_tokens': 1}})
        got = self.http.post(
            '/llm/endpoint/v1/chat/completions',
            headers={'authorization': f'Bearer {self.token}'},
            content=b'{"model": "q"}',
        )
        self.assertEqual(got.status_code, 200, got.content)
        # Dialled at the address the guard judged, for the host it judged (`urlguard.pin_for`).
        self.assertEqual(str(self.seen[0].url), 'https://93.184.216.34/v1/chat/completions')
        self.assertEqual(self.seen[0].headers['host'], 'models.acme.test')
        self.assertEqual(self.seen[0].headers['authorization'], 'Bearer srv-team')

    @mock.patch(
        'credentials_core.urlguard.socket.getaddrinfo',
        return_value=[(2, 1, 6, '', ('93.184.216.34', 443))],
    )
    def test_pi_reaches_the_team_model_server_at_the_address_the_pass_hands_out(self, _dns):
        # pi's openai-completions posts `<baseUrl>/chat/completions`, no `/v1` of its own.
        from agents_core import login

        self.reply = lambda r: json_reply(200, {'model': 'q', 'usage': {'prompt_tokens': 1}})
        base = llm_tokens.base_urls(['endpoint'])['endpoint']
        pi = json.loads(login.endpoint(base, self.token, 'q').files['models.json'])
        url = pi['providers']['endpoint']['baseUrl'] + '/chat/completions'
        got = self.http.post(
            urlsplit(url).path,
            headers={'authorization': f'Bearer {self.token}'},
            content=b'{"model": "q"}',
        )
        self.assertEqual(got.status_code, 200, got.content)
        # Dialled at the address the guard judged, for the host it judged (`urlguard.pin_for`).
        self.assertEqual(str(self.seen[0].url), 'https://93.184.216.34/v1/chat/completions')
        self.assertEqual(self.seen[0].headers['host'], 'models.acme.test')

    def test_a_team_server_on_a_private_address_is_refused(self):
        row = WorkspaceCredential.objects.get(workspace=self.ws)
        row.endpoint = {**row.endpoint, 'base_url': 'http://127.0.0.1:8080', 'auth_token': ''}
        row.save()
        got = self.http.post(
            '/llm/endpoint/v1/chat/completions',
            headers={'authorization': f'Bearer {self.token}'},
            content=b'{"model": "q"}',
        )
        self.assertEqual(got.status_code, 400, got.content)
        self.assertEqual(self.seen, [])

    def test_a_team_server_model_that_has_not_passed_test_server_is_refused(self):
        got = self.http.post(
            '/llm/endpoint/v1/chat/completions',
            headers={'authorization': f'Bearer {self.token}'},
            content=b'{"model": "untried"}',
        )
        self.assertEqual(got.status_code, 400, got.content)
        self.assertIn('Test server', got.json()['error']['message'])
        self.assertEqual(self.seen, [])
