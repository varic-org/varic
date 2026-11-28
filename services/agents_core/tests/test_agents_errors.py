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


if __name__ == '__main__':
    unittest.main()
