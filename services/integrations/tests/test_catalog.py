"""`integrations.catalog.describe()` — the one answer both planes serve.

Run from services/:
    python -m unittest integrations.tests.test_catalog -v

The route tests on each plane (`devtools/test_integrations_catalog.py`,
`orchestrator/tests/test_web_integrations.py`) compare their response to this function
byte-for-byte, so what is pinned here is the shape itself and that it is plain JSON.
"""

import json
import unittest

from integrations.catalog import describe

POSTGRES = {'id': 'postgres', 'name': 'Postgres', 'default_port': 5432}
MYSQL = {'id': 'mysql', 'name': 'MySQL', 'default_port': 3306}
SENTRY = {
    'id': 'sentry',
    'name': 'Sentry',
    'blurb': 'Errors and issues from your Sentry projects.',
    'url': 'https://mcp.sentry.dev/mcp',
    'address_help': 'Add /your-org after /mcp to limit it to one organization.',
    'token_label': 'Sentry auth token',
    'token_header': 'Authorization',
    'token_prefix': 'Sentry-Bearer ',
    'token_help': 'Sentry → Account Settings → Personal Tokens. Needs org:read and project:read.',
    'search': 'sentry errors issues',
    # Sign-in first, a pasted token second: the screen offers them in this order.
    'auth_modes': ['oauth', 'token'],
    'address_placeholder': '',
    'guide': '',
}


class Describe(unittest.TestCase):
    def test_the_shape_is_engines_presets_trackers_and_hosted_and_nothing_else(self):
        got = describe()
        self.assertEqual(set(got), {'engines', 'presets', 'trackers', 'hosted'})
        self.assertEqual(got['hosted'], [{'id': 'mongodb', 'name': 'MongoDB'}])
        jira = {'id': 'jira', 'name': 'Jira', 'preset': 'atlassian', 'needs': 'mcp'}
        self.assertIn(jira, got['trackers'])
        self.assertIn(POSTGRES, got['engines'])
        self.assertIn(MYSQL, got['engines'])
        self.assertIn(SENTRY, got['presets'])

    def test_an_engine_is_the_three_fields_a_form_needs_and_a_preset_is_whole(self):
        got = describe()
        for engine in got['engines']:
            self.assertEqual(set(engine), {'id', 'name', 'default_port'})
        for preset in got['presets']:
            self.assertEqual(set(preset), set(SENTRY))

    def test_it_is_plain_json_and_sorted_by_id(self):
        got = describe()
        self.assertEqual(json.loads(json.dumps(got)), got)
        for key in ('engines', 'presets'):
            ids = [row['id'] for row in got[key]]
            self.assertEqual(ids, sorted(ids))

    def test_each_call_is_a_fresh_copy(self):
        first = describe()
        first['engines'].clear()
        first['presets'][0]['name'] = 'mutated'
        self.assertIn(POSTGRES, describe()['engines'])
        self.assertIn(SENTRY, describe()['presets'])


if __name__ == '__main__':
    unittest.main()
