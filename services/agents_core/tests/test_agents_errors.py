import json
import unittest

from agents_core.events import map_event, readable


class ReadableTests(unittest.TestCase):
    def says(self, raw, *words):
        out = readable(raw)
        self.assertTrue(out.startswith(raw), out)
        for w in words:
            self.assertIn(w, out)

    def test_each_failure_names_what_the_person_can_do(self):
        self.says('API Error: 429 rate_limit_error', 'Wait')
        self.says('API Error: 500 overloaded', 'Wait')
        self.says(
            'Failed to authenticate. API Error: 401 OAuth access token has expired', 'Sign in again'
        )
        self.says('Not logged in · Please run /login', 'Sign in again')
        self.says('Invalid API key', 'Sign in again')
        self.says('Credit balance is too low', 'plan or billing')
        self.says('{"error":{"code":"insufficient_quota"}}', 'plan or billing')
        self.says('Prompt is too long', 'new chat')
        self.says('connect ECONNREFUSED 127.0.0.1:443 connection refused', 'reach')
        self.says('Provider unavailable.', 'reach')

    def test_a_billing_failure_is_not_read_as_a_rate_limit(self):
        self.assertNotIn('Wait', readable('429 insufficient_quota'))

    def test_an_error_nothing_matches_comes_back_as_it_is(self):
        self.assertEqual(readable('something odd'), 'something odd')

    def test_the_codex_json_detail_is_still_unwrapped(self):
        self.assertEqual(readable('{"detail": "No."}'), 'No.')

    def test_a_pi_error_reads_the_same_way(self):
        e = {
            'type': 'message_end',
            'message': {'role': 'assistant', 'stopReason': 'error', 'errorMessage': 'Overloaded.'},
        }
        self.assertIn('Wait', map_event(e)[2]['message'])
        e = {'type': 'auto_retry_end', 'success': False, 'finalError': 'Invalid API key'}
        self.assertIn('Sign in again', map_event(e)[2]['message'])

    def test_pis_status_and_json_is_a_sentence_naming_the_provider_in_its_words(self):
        raw = '400: {"message":"acme-labs/brand-new-1 is not a valid model ID","code":400}'
        want = ('OpenRouter answered 400. In OpenRouter’s words: '
                '“acme-labs/brand-new-1 is not a valid model ID”')  # fmt: skip
        self.assertEqual(readable(raw, 'openrouter'), want)
        e = {'type': 'message_end',
             'message': {'role': 'assistant', 'stopReason': 'error', 'errorMessage': raw}}  # fmt: skip
        self.assertEqual(map_event(e, 'openrouter')[2]['message'], want)
        wrapped = '401 {"error":{"message":"No auth credentials found","code":401}}'
        said = readable(wrapped, 'openrouter')
        self.assertTrue(said.startswith('OpenRouter answered 401. In OpenRouter’s words: “No auth'))
        self.assertIn('Sign in again', said)

    def test_what_is_not_that_shape_or_has_no_provider_is_left_alone(self):
        for raw in ('400: not json', '400: {"code":400}', '400: [1]'):
            self.assertEqual(readable(raw, 'openrouter'), raw)
        raw = '400: {"message":"nope"}'
        self.assertEqual(readable(raw), raw)

    def test_what_the_vendor_behind_a_gateway_said_is_kept_with_the_gateways_words(self):
        inner = '{"error":"tools not supported by this model"}'
        for raw_reason in (inner, '{"error":{"message":"tools not supported by this model"}}',
                           'tools not supported by this model'):  # fmt: skip
            body = {'error': {'message': 'Provider returned error', 'code': 400,
                              'metadata': {'raw': raw_reason, 'provider_name': 'DeepInfra'}}}  # fmt: skip
            said = readable(f'400 {json.dumps(body)}', 'openrouter')
            self.assertEqual(said, 'OpenRouter answered 400. In OpenRouter’s words: “Provider '
                                   'returned error: tools not supported by this model”')  # fmt: skip

    def test_a_cause_only_the_vendor_behind_the_gateway_named_still_gets_its_advice(self):
        body = {'error': {'message': 'Provider returned error', 'code': 400,
                          'metadata': {'raw': '{"error":{"code":"context_length_exceeded"}}'}}}  # fmt: skip
        self.assertIn('too long for the model', readable(f'400 {json.dumps(body)}', 'openrouter'))

    def test_a_key_in_what_the_vendor_said_is_never_shown(self):
        body = {'error': {'message': 'Provider returned error', 'code': 401,
                          'metadata': {'raw': 'bad key sk-abcdefghijklmnopqrstuvwx given'}}}  # fmt: skip
        said = readable(f'401 {json.dumps(body)}', 'openrouter')
        self.assertNotIn('sk-abcdefghijklmnopqrstuvwx', said)
        self.assertIn('[redacted]', said)


if __name__ == '__main__':
    unittest.main()
