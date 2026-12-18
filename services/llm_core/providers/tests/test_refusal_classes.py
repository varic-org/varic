"""A vendor's refusal says WHICH KIND it is, and carries the vendor's own words.

A real Google key (2026-10-06) answered 403 PERMISSION_DENIED "Your project has been denied
access. Please contact support." and chat said "Google rejected this credential (403) —
reconnect the Google key": the key was fine, the account behind it was denied. A 429 whose
quota was zero said "retry shortly", which no amount of retrying fixes.

Five classes, one advice each — auth / permission / quota / rate / server — and the vendor's
own sentence appended to every one, redacted and capped.

Run: cd services && python3 -m unittest llm_core.providers.tests.test_refusal_classes -v
"""

import unittest
from unittest import mock

import httpx

from llm_core import vendor_tools as vt
from llm_core.providers import base, resend

TOOLS = [{'name': 'read_file', 'description': 'Read.', 'input_schema': {'type': 'object'}}]
KEY = 'sk-proj-THISISTHEKEYTHATWASSPENT1234'
HOST = 'http://127.0.0.1:8099'

# vendor -> (provider, model, base_url, the error envelope that vendor wraps `message` in)
_OPENAI = lambda m, **k: {'error': {'message': m, **k}}  # noqa: E731
_GOOGLE = lambda m, **k: {'error': {'code': 0, 'message': m, **k}}  # noqa: E731
_ANTHROPIC = lambda m, **k: {'type': 'error', 'error': {'message': m, **k}}  # noqa: E731


def setUpModule():
    # Resends here would wait the real backoff; what is resent is `test_resend`'s.
    unittest.enterModuleContext(mock.patch.object(resend, 'BACKOFF_S', (0, 0)))


def _refused(provider, status, body, base_url=None, text=None):
    def handler(_request):
        if text is not None:
            return httpx.Response(status, text=text)
        return httpx.Response(status, json=body)

    with unittest.TestCase().assertRaises(base.VendorRefused) as caught:
        vt.tool_round(
            provider,
            'some-model',
            KEY,
            [{'role': 'user', 'content': 'hi'}],
            TOOLS,
            system='s',
            transport=httpx.MockTransport(handler),
            base_url=base_url,
        )
    return caught.exception


class _Case(unittest.TestCase):
    def setUp(self):
        base._SERVER_FACTS.clear()
        self.addCleanup(base._SERVER_FACTS.clear)


class Auth(_Case):
    """401: the key itself was refused — reconnecting it is the fix."""

    def test_openai(self):
        exc = _refused(
            'openai', 401, _OPENAI('Incorrect API key provided.', code='invalid_api_key')
        )
        self.assertIn('reconnect the OpenAI key', str(exc))
        self.assertIn('Incorrect API key provided.', str(exc))
        self.assertEqual(exc.status, 401)

    def test_google_spells_a_dead_key_as_a_400(self):
        body = _GOOGLE(
            'API key not valid. Please pass a valid API key.',
            status='INVALID_ARGUMENT',
            details=[{'reason': 'API_KEY_INVALID'}],
        )
        exc = _refused('google', 400, body)
        self.assertIn('reconnect the Google key', str(exc))
        self.assertIn('API key not valid', str(exc))

    def test_your_server(self):
        exc = _refused('endpoint', 401, _ANTHROPIC('bad token'), base_url=HOST)
        self.assertIn('your server rejected the key', str(exc))
        self.assertIn('bad token', str(exc))


class Permission(_Case):
    """403: the key was ACCEPTED; the account or project behind it is denied."""

    WORDS = 'Your project has been denied access. Please contact support.'

    def _assert_permission(self, exc, who):
        said = str(exc)
        self.assertIn(f'{who} accepted the key', said)
        self.assertNotIn('reconnect', said)
        self.assertNotIn('rejected this credential', said)
        self.assertEqual(exc.status, 403)

    def test_google(self):
        exc = _refused('google', 403, _GOOGLE(self.WORDS, status='PERMISSION_DENIED'))
        self._assert_permission(exc, 'Google')
        self.assertIn(self.WORDS, str(exc))

    def test_openai(self):
        words = 'Project does not have access to model gpt-5.6-sol'
        exc = _refused('openai', 403, _OPENAI(words, code='model_not_found'))
        self._assert_permission(exc, 'OpenAI')
        self.assertIn(words, str(exc))

    def test_your_server(self):
        exc = _refused('endpoint', 403, _ANTHROPIC('not for this team'), base_url=HOST)
        self._assert_permission(exc, 'your server')
        self.assertIn('not for this team', str(exc))


class Quota(_Case):
    """A 429 that is no quota at all (or a 402) is billing, and retrying does not fix it."""

    def _assert_quota(self, exc, who):
        said = str(exc)
        self.assertIn(f'{who} says this key has no quota', said)
        self.assertNotIn('retry shortly', said)

    def test_google_limit_zero(self):
        words = (
            'You exceeded your current quota. Quota exceeded for metric: '
            'generativelanguage.googleapis.com/generate_content_free_tier_input_token_count, '
            'limit: 0, model: gemini-3.1-pro'
        )
        exc = _refused('google', 429, _GOOGLE(words, status='RESOURCE_EXHAUSTED'))
        self._assert_quota(exc, 'Google')
        self.assertIn('limit: 0', str(exc))

    def test_openai_insufficient_quota(self):
        words = 'You exceeded your current quota, please check your plan and billing details.'
        exc = _refused(
            'openai', 429, _OPENAI(words, type='insufficient_quota', code='insufficient_quota')
        )
        self._assert_quota(exc, 'OpenAI')
        self.assertIn(words, str(exc))

    def test_your_server_402(self):
        exc = _refused('endpoint', 402, _ANTHROPIC('out of credit'), base_url=HOST)
        self._assert_quota(exc, 'your server')


class Spent(_Case):
    """A 429 whose quota comes back in hours is not "retry shortly". A real Google key
    (2026-10-07) on the free tier's 20 requests a day answered the message below, and chat
    said "Google is rate-limiting this key — retry shortly."."""

    LEAD = (
        'You exceeded your current quota, please check your plan and billing details. For '
        'more information on this error, head to: https://ai.google.dev/gemini-api/docs/'
        'rate-limits. To monitor your current usage, head to: https://ai.dev/rate-limit. \n'
    )
    METRIC = (
        '* Quota exceeded for metric: generativelanguage.googleapis.com/'
        'generate_content_free_tier_requests, limit: 20, model: gemini-3.6-flash'
    )

    def _assert_spent(self, exc):
        said = str(exc)
        self.assertIn('Google says this key’s quota is used up (429)', said)
        self.assertIn('Retrying before it resets will not help', said)
        self.assertNotIn('retry shortly', said)
        self.assertEqual(exc.status, 429)

    def test_a_retry_time_in_hours_is_a_used_up_quota_and_the_time_is_quoted(self):
        words = self.LEAD + self.METRIC + '\nPlease retry in 5h13m12.5s.'
        exc = _refused('google', 429, _GOOGLE(words, status='RESOURCE_EXHAUSTED'))
        self._assert_spent(exc)
        self.assertIn('limit: 20, model: gemini-3.6-flash', str(exc))
        self.assertIn('it comes back in about 5 h 13 min', str(exc))
        self.assertNotIn('5h13m12.5s', str(exc))  # said once, in words a person reads
        self.assertNotIn('head to:', str(exc))  # the two lines of links are not the diagnosis

    def test_two_metrics_do_not_push_the_retry_time_out_of_the_quote(self):
        words = self.LEAD + self.METRIC + '\n' + self.METRIC + '\nPlease retry in 5h13m.'
        exc = _refused('google', 429, _GOOGLE(words, status='RESOURCE_EXHAUSTED'))
        self._assert_spent(exc)
        self.assertIn('it comes back in about 5 h 13 min', str(exc))
        self.assertEqual(str(exc).count('Quota exceeded for metric'), 1)  # said once

    def test_the_retry_delay_detail_alone_says_so(self):
        body = _GOOGLE(
            'Resource has been exhausted.',
            status='RESOURCE_EXHAUSTED',
            details=[{'@type': 'type.googleapis.com/google.rpc.RetryInfo', 'retryDelay': '18792s'}],
        )
        self._assert_spent(_refused('google', 429, body))

    def test_a_per_day_quota_id_says_so_without_a_retry_time(self):
        body = _GOOGLE(
            'Quota exceeded.',
            status='RESOURCE_EXHAUSTED',
            details=[
                {
                    '@type': 'type.googleapis.com/google.rpc.QuotaFailure',
                    'violations': [
                        {'quotaId': 'GenerateRequestsPerDayPerProjectPerModel-FreeTier'}
                    ],
                }
            ],
        )
        self._assert_spent(_refused('google', 429, body))

    def test_the_free_tier_request_metric_with_no_retry_time_is_the_daily_one(self):
        exc = _refused('google', 429, _GOOGLE(self.LEAD + self.METRIC, status='RESOURCE_EXHAUSTED'))
        self._assert_spent(exc)

    def test_a_retry_time_in_seconds_is_still_a_rate_limit_on_the_same_metric(self):
        words = self.LEAD + self.METRIC + '\nPlease retry in 41.5s.'
        exc = _refused('google', 429, _GOOGLE(words, status='RESOURCE_EXHAUSTED'))
        self.assertIn('Google is rate-limiting this key — retry shortly (in about 42 s).', str(exc))
        self.assertNotIn('41.5s', str(exc))

    def test_a_couple_of_minutes_is_a_rate_limit_and_more_is_not(self):
        for delay, kind in (('120s', 'rate'), ('2m0s', 'rate'), ('301s', 'spent'), ('1h', 'spent')):
            error = {'message': f'Slow down. Please retry in {delay}.'}
            self.assertEqual(base._refusal_class(429, error), kind, delay)


#: Google's answer to a Gemini 3.1 Pro call on a free-tier key, as a CLI logged it on
#: 2026-10-06 (the SDK wrapper removed, nothing else changed).
PRO_LIMIT_ZERO = (
    'You exceeded your current quota, please check your plan and billing details. For more '
    'information on this error, head to: https://ai.google.dev/gemini-api/docs/rate-limits. '
    'To monitor your current usage, head to: https://ai.dev/rate-limit. \n'
    '* Quota exceeded for metric: generativelanguage.googleapis.com/'
    'generate_content_free_tier_input_token_count, limit: 0, model: gemini-3.1-pro\n'
    '* Quota exceeded for metric: generativelanguage.googleapis.com/'
    'generate_content_free_tier_requests, limit: 0, model: gemini-3.1-pro\n'
    '* Quota exceeded for metric: generativelanguage.googleapis.com/'
    'generate_content_free_tier_requests, limit: 0, model: gemini-3.1-pro\n'
    '* Quota exceeded for metric: generativelanguage.googleapis.com/'
    'generate_content_free_tier_input_token_count, limit: 0, model: gemini-3.1-pro\n'
    'Please retry in 3h33m47.711506783s.'
)
#: The Flash daily quota, same day, same key.
FLASH_SPENT = Spent.LEAD + Spent.METRIC + '\nPlease retry in 3h33m47.711506783s.'


def _quote(said):
    return said[said.index('“') + 1 : said.rindex('”')]


class TheRecordedBodies(_Case):
    """What a real ticket showed for the first body: "…ric: generativelanguage.googleapis
    .com/[redacted], limit: 0, model: gemini-3.1-pro * Quota exceeded for m… Please retry
    in 3h33m47.711506783s." beside "Retrying will not help"."""

    def test_a_limit_of_zero_says_the_plan_lacks_the_model_and_names_no_retry_time(self):
        kind, said = base.refusal_sentence('google', 429, {'message': PRO_LIMIT_ZERO})
        self.assertEqual(kind, 'quota')
        self.assertIn('Google says this key has no quota for this (429)', said)
        self.assertIn('does not include this model', said)
        self.assertIn('Retrying will not help.', said)
        self.assertNotIn('retry in', said.lower())
        self.assertNotIn('3h33m', said)

    def test_a_quota_that_resets_says_when_it_comes_back_and_not_that_retrying_is_futile(self):
        kind, said = base.refusal_sentence('google', 429, {'message': FLASH_SPENT})
        self.assertEqual(kind, 'spent')
        self.assertIn('it comes back in about 3 h 34 min', said)
        self.assertNotIn('Retrying will not help.', said)
        self.assertNotIn('3h33m47', said)
        self.assertNotIn('Please retry in', said)

    def test_a_quota_that_resets_with_no_time_says_when_the_quota_resets(self):
        _kind, said = base.refusal_sentence('google', 429, {'message': Spent.LEAD + Spent.METRIC})
        self.assertIn('it comes back when the quota resets', said)

    def test_the_quote_is_whole_sentences_and_names_the_metric(self):
        for body in (PRO_LIMIT_ZERO, FLASH_SPENT):
            _kind, said = base.refusal_sentence('google', 429, {'message': body})
            quote = _quote(said)
            self.assertNotIn('[redacted]', quote, quote)
            self.assertNotIn('*', quote)
            self.assertTrue(quote[0].isupper(), quote)
            self.assertFalse(quote.startswith('…'), quote)
            self.assertIn('generate_content_free_tier_requests, limit: ', quote)
            self.assertRegex(quote, r'model: gemini-3\.\d-\w+$')
            self.assertLessEqual(len(quote), 300)

    def test_a_sentence_too_long_to_quote_is_cut_at_a_clause_with_one_ellipsis_at_the_end(self):
        clause = 'the request named a thing that is not allowed here'
        words = base._words(None, {'message': ', '.join([clause] * 9) + '.'})
        self.assertLessEqual(len(words), 301)
        self.assertTrue(words.endswith(clause + '…'), words)
        self.assertEqual(words.count('…'), 1)


class WhatIsRedacted(_Case):
    """A name is not a key. Key shapes still go, wherever they sit in the sentence."""

    def _said(self, message):
        return base._words(None, {'message': message})

    def test_metric_and_model_names_are_kept(self):
        for name in (
            'generate_content_free_tier_input_token_count',
            'generativelanguage.googleapis.com/generate_content_free_tier_input_token_count',
            'claude-opus-four-eight-with-a-very-long-suffix-name',
        ):
            self.assertIn(name, self._said(f'Quota exceeded for metric: {name}, limit: 0'))

    def test_key_shapes_are_still_redacted(self):
        for secret in (
            KEY,
            'sk-ant-api03-' + 'aB3' * 12,
            'AIzaSyD' + 'x9Q' * 11,
            'Bearer abc.def.ghi',
            'a3f9' * 12,  # long hex
            'QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVo0NTY3ODkwYWJj',  # long base64
            'abcdefghijklmnopqrstuvwxyzabcdefghijklmnopqrstuv',  # one long opaque run
        ):
            said = self._said(f'The key {secret} was refused.')
            self.assertNotIn(secret.removeprefix('Bearer '), said, secret)
            self.assertIn('[redacted]', said)


class FromACliLine(_Case):
    """A model CLI's log line is a vendor's sentence with no response behind it. The same
    classes and the same sentences, so a ticket and a chat turn say one thing."""

    def test_the_sentence_is_the_http_one(self):
        kind, said = base.refusal_sentence('google', 429, {'message': Spent.METRIC})
        self.assertEqual(kind, 'spent')
        self.assertIn('Google says this key’s quota is used up (429)', said)
        self.assertIn('In Google’s words: “Quota exceeded for metric', said)

    def test_an_unknown_status_is_left_out_of_the_sentence(self):
        kind, said = base.refusal_sentence(
            'openai', None, {'message': 'x', 'code': 'insufficient_quota'}
        )
        self.assertEqual(kind, 'quota')
        self.assertIn('OpenAI says this key has no quota for this —', said)
        self.assertNotIn('None', said)


class Rate(_Case):
    """A 429 with quota left is a real rate limit: retrying shortly IS the advice."""

    def test_google(self):
        words = 'Quota exceeded for metric: requests per minute, limit: 15. Please retry in 12s.'
        exc = _refused('google', 429, _GOOGLE(words, status='RESOURCE_EXHAUSTED'))
        self.assertIn('Google is rate-limiting this key — retry shortly (in about 12 s).', str(exc))
        self.assertIn('limit: 15', str(exc))

    def test_openai(self):
        exc = _refused('openai', 429, _OPENAI('Rate limit reached.', code='rate_limit_exceeded'))
        self.assertIn('OpenAI is rate-limiting this key — retry shortly.', str(exc))
        self.assertIn('Rate limit reached.', str(exc))

    def test_your_server(self):
        exc = _refused('endpoint', 429, _ANTHROPIC('slow down'), base_url=HOST)
        self.assertIn('your server is rate-limiting this key — retry shortly.', str(exc))


class Server(_Case):
    """5xx: theirs to fix. The status, and their words when they sent any."""

    def test_each_vendor(self):
        for provider, body, url in (
            ('openai', _OPENAI('The server had an error.'), None),
            ('google', _GOOGLE('Internal error encountered.', status='INTERNAL'), None),
            ('endpoint', _ANTHROPIC('model crashed'), HOST),
        ):
            with self.subTest(provider=provider):
                exc = _refused(provider, 500, body, base_url=url)
                self.assertIn('answered 500', str(exc))
                self.assertIn(body['error']['message'], str(exc))


class ARequestTheVendorWillNotTake(_Case):
    """A 4xx no class above names (a model id the vendor does not know): the vendor's words
    are the diagnosis. "Check that server's own log" is advice about the user's OWN server,
    and the same request sent again gets the same answer."""

    WORDS = 'acme-labs/brand-new-1 is not a valid model ID'

    def test_a_hosted_vendor_is_not_called_your_server_and_retry_is_not_the_advice(self):
        for provider in ('openrouter', 'openai'):
            with self.subTest(provider=provider):
                said = str(_refused(provider, 400, _OPENAI(self.WORDS, code=400)))
                who = base._who(provider)
                self.assertEqual(
                    said, f'{who} refused this request (400). In {who}’s words: “{self.WORDS}”'
                )

    def test_a_hosted_vendors_5xx_says_retry_and_names_no_log(self):
        said = str(_refused('openrouter', 502, None, text='<html>Bad Gateway</html>'))
        self.assertEqual(said, 'OpenRouter answered 502 — retry in a moment.')

    def test_the_users_own_server_is_still_pointed_at_its_log(self):
        said = str(_refused('endpoint', 400, _OPENAI('no such model'), base_url=HOST))
        self.assertIn('your server answered 400 — retry, and check that server’s own log', said)


class TheWordsAreSafeToShow(_Case):
    def test_the_key_that_was_spent_never_comes_back(self):
        words = f'Incorrect API key provided: {KEY}. Find yours at the dashboard.'
        exc = _refused('openai', 401, _OPENAI(words))
        self.assertNotIn(KEY, str(exc))
        self.assertIn('Incorrect API key provided', str(exc))

    def test_a_token_shape_is_redacted(self):
        blob = 'A' * 48
        exc = _refused('google', 403, _GOOGLE(f'denied for {blob}'))
        self.assertNotIn(blob, str(exc))

    def test_the_words_are_capped(self):
        exc = _refused('openai', 500, _OPENAI('word ' * 400))
        self.assertLess(len(str(exc)), 420)

    def test_a_page_that_is_not_the_vendors_envelope_adds_nothing(self):
        exc = _refused('openai', 502, None, text='<html><body>Bad Gateway</body></html>')
        self.assertNotIn('html', str(exc))
        self.assertIn('answered 502', str(exc))

    def test_no_words_no_trailer(self):
        exc = _refused('openai', 401, {})
        self.assertEqual(
            str(exc),
            'OpenAI rejected this credential (401) — '
            'reconnect the OpenAI key for this project and retry.',
        )


if __name__ == '__main__':
    unittest.main()
