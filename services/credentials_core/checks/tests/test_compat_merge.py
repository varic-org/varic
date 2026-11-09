"""`compat` has one merge rule (`readiness.merged_compat`), used by the save and by a check run on
the saved connection: what a test just found wins per model, and what other models measured
survives only while the address and key are unchanged.

Run: python -m unittest credentials_core.checks.tests.test_compat_merge
"""

import unittest

from credentials_core.checks.readiness import merged_compat

URL, KEY = 'https://gpu.acme.example', 'zz-key'
STORED = {
    'base_url': URL,
    'auth_token': KEY,
    'compat': {'wire': 'messages', 'models': {'big': {'window': 32768}, 'small': {'window': 8192}}},
}


class CompatMergeTests(unittest.TestCase):
    def test_a_save_after_testing_one_model_keeps_what_the_others_measured(self):
        found = {'wire': 'messages', 'models': {'small': {'window': 16384}}}
        got = merged_compat(STORED, URL, KEY, found)
        self.assertEqual(got['models'], {'big': {'window': 32768}, 'small': {'window': 16384}})

    def test_a_check_run_adds_its_measurement_and_keeps_the_wire(self):
        got = merged_compat(STORED, URL, KEY, {'models': {'new': {'window': 4096}}})
        self.assertEqual(got['wire'], 'messages')
        self.assertEqual(set(got['models']), {'big', 'small', 'new'})

    def test_another_address_or_key_forgets_what_was_measured_before(self):
        found = {'wire': 'chat-completions', 'models': {'small': {'window': 4096}}}
        for url, key in (('https://other.example', KEY), (URL, 'zz-new-key')):
            with self.subTest(url=url, key=key):
                self.assertEqual(merged_compat(STORED, url, key, found), found)


if __name__ == '__main__':
    unittest.main()
