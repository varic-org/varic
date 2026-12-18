"""A box job's model calls go through Varic, and the box never holds a model key (R435).

The box job is handed a job token (`vjt_…`) and Varic's `/llm/<vendor>/…` as its base URL;
boxlink swaps the project's real key in and streams the vendor's answer back unchanged. The
vendor here is an httpx stub transport and Redis an in-memory fake -- no gate boots either.
What is asserted is what a job and its owner live with:

  * the stream reaches the job byte for byte, with the real key upstream and the token not;
  * an unknown, expired or revoked token is 401, and ending the unit revokes its tokens;
  * a path outside the allowlist is 404 and never reaches the vendor;
  * every call leaves a usage row, priced, on the unit that made it;
  * too many calls, or too many open streams on one token, is 429 with `retry-after`.

TransactionTestCase: boxlink resolves the token on its own thread.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_llm_proxy
"""

import json
import os
import time
from datetime import timedelta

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
from devtools import host_work as hw
from devtools import llm_tokens
from devtools.factories import attach_box, give_anthropic, mkproject
from devtools.models import HostWork, JobLlmToken, LlmProxyUsage, ProjectCredential

SSE = [
    b'event: message_start\ndata: {"type":"message_start","message":{"model":"claude-haiku-5-5",'
    b'"usage":{"input_tokens":12,"cache_read_input_tokens":100,'
    b'"cache_creation_input_tokens":0,"output_tokens":1}}}\n\n',
    b'event: content_block_delta\ndata: {"type":"content_block_delta","index":0,'
    b'"delta":{"type":"text_delta","text":"hi"}}\n\n',
    b'event: message_delta\ndata: {"type":"message_delta","delta":{"stop_reason":"end_turn"},'
    b'"usage":{"output_tokens":7}}\n\n',
    b'event: message_stop\ndata: {"type":"message_stop"}\n\n',
]


async def chunks(parts):
    for part in parts:
        yield part


def json_reply(status, body):
    # Streamed like a real transport: `httpx.Response(json=...)` arrives already read.
    raw = json.dumps(body).encode()
    return httpx.Response(
        status, headers={'content-type': 'application/json'}, content=chunks([raw])
    )


class FakeRedis:
    """The stream cap's sorted sets of open ids; `eval` answers the bucket script with whatever
    the test set (ms to wait, 0 = admitted) and runs the open script as the Lua would. The Lua
    itself is exercised against a real Redis in the PR's live check, not here."""

    def __init__(self):
        self.keys, self.wait_ms = {}, 0

    def fill(self, key, n, expires=None):
        """`n` opens held on `key` until `expires` (default: an hour from now)."""
        until = time.time() + 3600 if expires is None else expires
        self.keys.setdefault(key, {}).update({f'held-{i}-{until}': until for i in range(n)})

    def open(self, key) -> int:
        return len(self.keys.get(key, {}))

    async def zrem(self, key, member):
        return self.keys.get(key, {}).pop(member, None) is not None

    async def eval(self, script, numkeys, *args):
        if script != llm_limits._OPEN:
            return self.wait_ms
        key, now, ttl, cap, lease = args
        held = {m: t for m, t in self.keys.get(key, {}).items() if t > now}
        self.keys[key] = held
        if len(held) >= cap:
            return 0
        held[lease] = now + ttl
        return 1


class LlmProxyTestCase(TransactionTestCase):
    def setUp(self):
        user = User.objects.create(username='dev')
        self.project = mkproject(owner=user, name='acme', execution_mode='cloud')
        give_anthropic(self.project, key='sk-ant-real')
        cred = ProjectCredential.objects.create(project=self.project)
        cred.extra_provider_keys = {'openai': 'sk-openai-real'}
        cred.save()
        self.host = attach_box(self.project, work_kinds=['setup', 'tickets'])
        self.work = HostWork.objects.create(
            project=self.project,
            workspace_id=self.project.workspace_id,
            kind=HostWork.Kind.TICKETS,
            state=HostWork.State.RUNNING,
            host=self.host,
            claimed_at=timezone.now(),
            lease_expires_at=timezone.now() + timedelta(minutes=10),
        )
        self.token = llm_tokens.mint(self.work, ['anthropic', 'openai'])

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
        llm_limits._client = self.redis
        self.addCleanup(setattr, llm_proxy, 'TRANSPORT', None)
        self.addCleanup(setattr, llm_proxy, '_http', {})
        self.addCleanup(setattr, llm_limits, '_client', None)
        self.http = TestClient(boxlink.app)
        self.http.__enter__()
        self.addCleanup(self.http.__exit__, None, None, None)

    def messages(self, token=None, path='/llm/anthropic/v1/messages', **headers):
        return self.http.post(
            path,
            headers={
                'x-api-key': token or self.token,
                'anthropic-version': '2023-06-01',
                'anthropic-beta': 'prompt-caching-2024-07-31',
                **headers,
            },
            content=json.dumps({'model': 'claude-haiku-5-5', 'stream': True}),
        )


class TestStreaming(LlmProxyTestCase):
    def test_the_stream_reaches_the_job_byte_for_byte(self):
        got = self.messages()
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.content, b''.join(SSE))
        self.assertTrue(got.headers['content-type'].startswith('text/event-stream'))

    def test_the_real_key_goes_upstream_and_the_token_does_not(self):
        self.messages()
        (sent,) = self.seen
        self.assertEqual(str(sent.url), 'https://api.anthropic.com/v1/messages')
        self.assertEqual(sent.headers['x-api-key'], 'sk-ant-real')
        self.assertEqual(sent.headers['anthropic-beta'], 'prompt-caching-2024-07-31')
        self.assertEqual(sent.headers['anthropic-version'], '2023-06-01')
        self.assertNotIn(self.token, str(sent.headers))
        # Compressed, the stream still reaches the job intact but the usage tap reads nothing:
        # a live Anthropic call gzips unless told not to (httpx asks for gzip by default).
        self.assertEqual(sent.headers['accept-encoding'], 'identity')
        self.assertEqual(json.loads(sent.content)['model'], 'claude-haiku-5-5')

    def test_the_query_string_passes_through(self):
        # The claude CLI posts to /v1/messages?beta=true.
        self.messages(path='/llm/anthropic/v1/messages?beta=true')
        self.assertEqual(str(self.seen[0].url), 'https://api.anthropic.com/v1/messages?beta=true')

    def test_count_tokens_passes_through(self):
        self.reply = lambda r: json_reply(200, {'input_tokens': 42})
        got = self.messages(path='/llm/anthropic/v1/messages/count_tokens')
        self.assertEqual(got.json(), {'input_tokens': 42})
        self.assertEqual(
            str(self.seen[0].url), 'https://api.anthropic.com/v1/messages/count_tokens'
        )

    def test_openai_takes_a_bearer_token_and_gets_the_project_key(self):
        body = {'model': 'gpt-6-luna', 'usage': {'input_tokens': 10, 'output_tokens': 4}}
        self.reply = lambda r: json_reply(200, body)
        got = self.http.post(
            '/llm/openai/v1/responses',
            headers={'authorization': f'Bearer {self.token}'},
            content=b'{"model":"gpt-6-luna"}',
        )
        self.assertEqual(got.status_code, 200)
        self.assertEqual(str(self.seen[0].url), 'https://api.openai.com/v1/responses')
        self.assertEqual(self.seen[0].headers['authorization'], 'Bearer sk-openai-real')
        row = LlmProxyUsage.objects.get()
        self.assertEqual((row.model, row.input_tokens, row.output_tokens), ('gpt-6-luna', 10, 4))

    def test_a_vendor_error_reaches_the_job_unchanged(self):
        err = {'type': 'error', 'error': {'type': 'overloaded_error', 'message': 'busy'}}
        self.reply = lambda r: json_reply(529, err)
        got = self.messages()
        self.assertEqual(got.status_code, 529)
        self.assertEqual(got.json(), err)


class TestUsage(LlmProxyTestCase):
    def test_every_call_leaves_a_priced_usage_row_on_its_unit(self):
        self.messages()
        row = LlmProxyUsage.objects.get()
        self.assertEqual(row.host_work_id, self.work.id)
        self.assertEqual(row.project_id, self.project.id)
        self.assertEqual(
            (row.vendor, row.model, row.status), ('anthropic', 'claude-haiku-5-5', 200)
        )
        self.assertEqual((row.input_tokens, row.output_tokens), (12, 7))
        self.assertEqual((row.cache_read_tokens, row.cache_write_tokens), (100, 0))
        # haiku: 12 x $0.10 + 100 x $0.01 + 7 x $0.50 per MTok; the column keeps 6 decimals
        self.assertEqual(
            float(row.cost_usd), round((12 * 0.1 + 100 * 0.01 + 7 * 0.5) / 1_000_000, 6)
        )

    def test_a_token_over_its_spend_cap_is_refused(self):
        JobLlmToken.objects.filter(host_work=self.work).update(spend_cap_usd='0.000001')
        self.messages()
        got = self.messages()
        self.assertEqual(got.status_code, 403)
        error = got.json()['error']
        self.assertIn('spend cap', error['message'])
        # The code a worker names it by: the Claude CLI hands back only the message.
        self.assertEqual(error['type'], 'varic_spend_cap')
        self.assertIn('(varic_spend_cap)', error['message'])
        self.assertIn('Nothing is wrong with your key', error['message'])
        self.assertEqual(len(self.seen), 1)


class TestRefusals(LlmProxyTestCase):
    def test_an_unknown_token_is_401(self):
        got = self.messages(token='vjt_' + 'x' * 40)
        self.assertEqual(got.status_code, 401)
        self.assertEqual(got.json()['error']['type'], 'authentication_error')
        self.assertEqual(self.seen, [])

    def test_an_expired_token_is_401(self):
        JobLlmToken.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.messages().status_code, 401)
        self.assertEqual(self.seen, [])

    def test_a_revoked_token_is_401(self):
        JobLlmToken.objects.update(revoked_at=timezone.now())
        self.assertEqual(self.messages().status_code, 401)

    def test_ending_the_unit_revokes_its_tokens(self):
        hw.finish(self.work, state=HostWork.State.DONE, reason='')
        self.assertEqual(self.messages().status_code, 401)
        self.assertEqual(self.seen, [])

    def test_a_path_outside_the_allowlist_is_404(self):
        for path in (
            '/llm/anthropic/v1/files',
            '/llm/anthropic/v1/messages/batches',
            '/llm/openai/v1/files',
            '/llm/google/v1beta/models',
        ):
            with self.subTest(path=path):
                self.assertEqual(self.messages(path=path).status_code, 404)
        self.assertEqual(self.seen, [])

    def test_a_vendor_the_token_was_not_minted_for_is_refused(self):
        narrow = llm_tokens.mint(self.work, ['anthropic'])
        got = self.http.post(
            '/llm/openai/v1/chat/completions',
            headers={'authorization': f'Bearer {narrow}'},
            content=b'{}',
        )
        self.assertEqual(got.status_code, 403)
        self.assertEqual(self.seen, [])


class TestRateLimits(LlmProxyTestCase):
    def test_an_empty_project_bucket_is_429_with_retry_after(self):
        self.redis.wait_ms = 1500
        got = self.messages()
        self.assertEqual(got.status_code, 429)
        self.assertEqual(got.headers['retry-after'], '2')
        self.assertEqual(got.json()['error']['type'], 'rate_limit_error')
        self.assertEqual(self.seen, [])

    def test_too_many_open_streams_on_one_token_is_429(self):
        token = JobLlmToken.objects.get(host_work=self.work, vendors=['anthropic', 'openai'])
        self.redis.fill(llm_limits.STREAMS.format(token.id), llm_limits.STREAMS_PER_TOKEN)
        got = self.messages()
        self.assertEqual(got.status_code, 429)
        self.assertIn('retry-after', got.headers)
        self.assertEqual(self.seen, [])

    def test_a_finished_stream_gives_its_slot_back(self):
        self.messages()
        token = JobLlmToken.objects.get(host_work=self.work, vendors=['anthropic', 'openai'])
        self.assertEqual(self.redis.open(llm_limits.STREAMS.format(token.id)), 0)
