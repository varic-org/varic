"""A row saved from a preset round-trips `public_config.preset` on the cloud plane.

Browse (R384) writes an ordinary by-address row — `integration = 'http'`,
`public_config = {transport, url, preset}`, the composed header as the `headers` secret —
through the same `POST /connections/` every door uses. The create route stores
`public_config` as given and the list serves it back whole, which is what lets the page
draw the preset's mark and Browse say Connected. This pins that the cloud plane keeps the
key rather than, say, filtering `public_config` to the keys a card declared; the local plane's
create is driven by the browser gate (`test_browser_integrations.py`).

Run via preflight's backend gate:
    infra/scripts/backend_tests.sh devtools.tests.test_conn_preset
"""

import json

from django.contrib.auth.models import User
from django.test import TestCase

from ..factories import mkproject

CONNECTIONS = '/api/agent/workflow/connections/'
SENTRY = {'transport': 'http', 'url': 'https://mcp.sentry.dev/mcp', 'preset': 'sentry'}


class PresetRowRoundTrip(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('preset_user', 'preset@test.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.client.force_login(self.user)

    def _post(self, public_config, secrets):
        return self.client.post(
            CONNECTIONS,
            data=json.dumps(
                {
                    'project_id': self.project.id,
                    'integration': 'http',
                    'name': 'Sentry',
                    'public_config': public_config,
                    'secrets': secrets,
                }
            ),
            content_type='application/json',
        )

    def test_a_preset_row_lists_back_with_its_preset_beside_the_url(self):
        r = self._post(SENTRY, {'headers': json.dumps({'Authorization': 'Sentry-Bearer tok'})})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['public_config'], SENTRY, r.json())
        listed = self.client.get(f'{CONNECTIONS}?project_id={self.project.id}')
        self.assertEqual(listed.status_code, 200, listed.content)
        rows = [row for row in listed.json() if row['name'] == 'Sentry']
        self.assertEqual(len(rows), 1, listed.json())
        self.assertEqual(rows[0]['integration'], 'http', rows[0])
        self.assertEqual(rows[0]['public_config'], SENTRY, rows[0])
        # the composed header is a secret: its KEY is served, its value never is
        self.assertEqual(rows[0]['secret_keys'], ['headers'], rows[0])
        self.assertNotIn('Sentry-Bearer', listed.content.decode(), 'the token leaked')

    def test_a_rename_keeps_the_preset_beside_the_url(self):
        # A Replace posts the fields the form knows — for a by-address row, none — through
        # the same PUT every edit uses; `preset` is address-group state that must fill back
        # in, or the Sentry row loses its mark and Browse un-says Connected.
        made = self._post(SENTRY, {'headers': json.dumps({'Authorization': 'Sentry-Bearer tok'})})
        r = self.client.put(
            f'{CONNECTIONS}{made.json()["id"]}/',
            data=json.dumps(
                {
                    'project_id': self.project.id,
                    'integration': 'http',
                    'name': 'Sentry (acme)',
                    'public_config': {},
                    'secrets': {},
                }
            ),
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['name'], 'Sentry (acme)', r.json())
        self.assertEqual(r.json()['public_config'], SENTRY, r.json())
        self.assertEqual(r.json()['secret_keys'], ['headers'], r.json())

    def test_a_typed_address_carries_no_preset_key_at_all(self):
        typed = {'transport': 'http', 'url': 'https://logs.acme.com/mcp'}
        r = self._post(typed, {})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['public_config'], typed, r.json())
        self.assertNotIn('preset', r.json()['public_config'])
