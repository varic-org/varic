"""One server, however it is spelled; a blank key on it keeps the key stored (`endpoint_keep`).

infra/scripts/backend_tests.sh devtools.tests.test_endpoint_keep
"""

from django.test import SimpleTestCase

from credentials_core import urlguard
from credentials_core.urlguard import same_server

from ..endpoint_keep import kept_key


class SameServer(SimpleTestCase):
    def test_spellings_of_one_server(self):
        for a, b in [
            ('http://localhost:11434', 'http://127.0.0.1:11434/'),
            ('https://llm.acme.com/v1', 'https://llm.acme.com'),
            ('https://llm.acme.com/v1/', 'https://llm.acme.com/'),
        ]:
            self.assertTrue(same_server(a, b), (a, b))
        self.assertFalse(same_server('https://llm.acme.com', 'https://other.acme.com'))
        self.assertFalse(same_server('http://127.0.0.1:8000', 'http://127.0.0.1:9000'))

    def test_a_blank_key_keeps_the_stored_one_on_the_same_server_only(self):
        saved = {'base_url': 'http://localhost:8000', 'auth_token': 'kept'}
        self.assertEqual(kept_key(saved, 'http://127.0.0.1:8000/v1', ''), 'kept')
        self.assertEqual(kept_key(saved, 'http://127.0.0.1:8000', 'typed'), 'typed')
        self.assertEqual(kept_key(saved, 'http://box:8000', ''), '')
        self.assertEqual(kept_key({}, 'http://box:8000', ''), '')

    def test_the_https_refusal_names_no_project(self):
        self.assertNotIn('project', urlguard.CLOUD_NEEDS_HTTPS)


class ResultsFollowTheServer(SimpleTestCase):
    def test_retyping_the_server_another_way_keeps_the_other_models_results(self):
        from credentials_core.checks import readiness

        stored = {'base_url': 'http://localhost:8000', 'auth_token': 'k',
                  'checks': {'v': 2, 'models': {'a': {'verdict': 'ready'}}}}  # fmt: skip
        merged = readiness.merged(
            stored, 'http://127.0.0.1:8000/v1', 'k', 'b', {'verdict': 'ready'}
        )
        self.assertEqual(sorted(merged['models']), ['a', 'b'])
        other = readiness.merged(stored, 'http://box:8000', 'k', 'b', {'verdict': 'ready'})
        self.assertEqual(sorted(other['models']), ['b'], 'another server starts its record over')
