"""The spend cap counts every call it lets through.

  * Gemini's streamGenerateContent without `alt=sse` answers a JSON array: its usage is read;
  * a 2xx call whose usage the tap cannot read counts at the ceiling on its bytes, never $0,
    and never less than one full context of its model (R590): a `previous_response_id` call
    is billed its stored context, whatever its bytes;
  * an OpenAI Responses stream that ends `incomplete` or `failed` has its usage read;
  * a free count call stays free;
  * a stream the job left early counts its output at no less than its bytes;
  * a member's live passes share one open-stream count, and an open a crashed boxlink never
    closed is forgotten at its own expiry, however busy the slot stays since.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_llm_proxy_cap
"""

import json
from decimal import Decimal

from django.test import SimpleTestCase

from boxlink import llm_limits, llm_proxy
from boxlink.llm_usage import Tap, charge, floor, price
from devtools import llm_tokens
from devtools.models import LlmProxyUsage

from .test_llm_proxy import json_reply
from .test_llm_proxy_member import VENDORS, MemberPassTestCase

STREAMED = '/llm/google/v1beta/models/gemini-2.5-flash:streamGenerateContent'


class TheCapCountsEveryCall(MemberPassTestCase):
    def google(self, path=STREAMED, body=b'{"contents": []}'):
        got = self.http.post(path, headers={'x-goog-api-key': self.token}, content=body)
        self.assertEqual(got.status_code, 200, got.content)
        return LlmProxyUsage.objects.get()

    def test_a_gemini_json_array_answer_is_read_and_priced(self):
        self.reply = lambda r: json_reply(200, [
            {'candidates': [], 'modelVersion': 'gemini-2.5-flash'},
            {'candidates': [], 'modelVersion': 'gemini-2.5-flash',
             'usageMetadata': {'promptTokenCount': 900, 'candidatesTokenCount': 300}},
        ])  # fmt: skip
        row = self.google()
        self.assertEqual(
            (row.model, row.input_tokens, row.output_tokens), ('gemini-2.5-flash', 900, 300)
        )
        self.assertGreater(llm_proxy._spent(row.token), 0)

    def test_an_answer_whose_usage_cannot_be_read_is_not_free(self):
        self.reply = lambda r: json_reply(200, {'candidates': [{'text': 'x' * 4000}]})
        row = self.google(body=b'{"contents": "' + b'y' * 4000 + b'"}')
        self.assertGreater(llm_proxy._spent(row.token), 0)

    def test_a_count_call_stays_free(self):
        self.reply = lambda r: json_reply(200, {'totalTokens': 12})
        row = self.google(path=STREAMED.replace('streamGenerateContent', 'countTokens'))
        self.assertEqual(llm_proxy._spent(row.token), 0)

    def test_a_members_passes_share_one_open_stream_count(self):
        second = llm_tokens.mint_member(self.user, self.ws, VENDORS)
        key = llm_limits.STREAMS.format(llm_tokens.bucket_key(llm_tokens.resolve(second)))
        self.redis.fill(key, llm_limits.STREAMS_PER_MEMBER)
        self.assertEqual(self.messages().status_code, 429)

    def test_a_leaked_open_expires_on_its_own_however_busy_the_slot_stays(self):
        import time

        key = llm_limits.STREAMS.format(llm_tokens.bucket_key(llm_tokens.resolve(self.token)))
        self.redis.fill(key, llm_limits.STREAMS_PER_MEMBER, expires=time.time() - 1)  # leaked
        self.assertEqual(self.messages().status_code, 200)
        self.assertEqual(self.redis.open(key), 0, 'the finished call gave its own slot back')


class ACutStreamCountsItsBytes(MemberPassTestCase):
    def test_output_is_at_least_the_bytes_sent(self):
        u = {'model': 'claude-haiku-4-5', 'input_tokens': 10, 'output_tokens': 1,
             'cache_read_tokens': 0, 'cache_write_tokens': 0}  # fmt: skip
        cut = charge('v1/messages', u, None, b'x' * 40, 40_000, False, 200)
        self.assertEqual(cut, price({**u, 'output_tokens': 10_000}))
        self.assertEqual(charge('v1/messages', u, None, b'x' * 40, 40_000, True, 200), price(u))
        self.assertGreater(cut, Decimal(0))


NOTHING_READ = {'model': '', 'input_tokens': 0, 'output_tokens': 0,
                'cache_read_tokens': 0, 'cache_write_tokens': 0}  # fmt: skip


class AnUnreadCallCountsAFloor(SimpleTestCase):
    def test_a_tiny_previous_response_call_counts_its_models_full_context(self):
        body = json.dumps({'model': 'gpt-5.6-luna', 'previous_response_id': 'resp_1',
                           'input': 'go', 'max_output_tokens': 16}).encode()  # fmt: skip
        got = charge('v1/responses', dict(NOTHING_READ), None, body, 50, False, 200)
        self.assertEqual(got, floor('gpt-5.6-luna'))
        self.assertGreater(got, Decimal('0.1'))

    def test_an_unknown_model_counts_the_widest_context_at_the_dearest_rate(self):
        self.assertGreater(floor('nobody/knows'), floor('gpt-5.6-luna'))

    def test_bytes_still_count_when_they_say_more(self):
        body = b'{"model": "gpt-5.6-luna", "input": "' + b'y' * 40_000_000 + b'"}'
        got = charge('v1/responses', dict(NOTHING_READ), None, body, 0, True, 200)
        self.assertGreater(got, floor('gpt-5.6-luna'))


class ResponsesEndsAreRead(SimpleTestCase):
    def test_incomplete_and_failed_carry_usage(self):
        for end in ('response.incomplete', 'response.failed'):
            with self.subTest(end=end):
                tap = Tap('text/event-stream')
                event = {'type': end, 'response': {'model': 'gpt-5.6-luna', 'usage': {
                    'input_tokens': 200_000, 'output_tokens': 16, 'total_tokens': 200_016,
                    'input_tokens_details': {'cached_tokens': 0}}}}  # fmt: skip
                tap.feed(b'data: ' + json.dumps(event).encode() + b'\n')
                u = tap.usage()
                self.assertEqual((u['input_tokens'], u['output_tokens']), (200_000, 16))
