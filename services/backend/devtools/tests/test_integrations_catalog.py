"""Integrations › catalog, cloud plane: the route serves `integrations.catalog.describe()`
byte-for-byte, behind project membership.

Run via preflight's backend gate:
    infra/scripts/backend_tests.sh devtools.tests.test_integrations_catalog

The local twin is `orchestrator/tests/test_web_integrations.py`; both compare their wire
answer to the SAME function, which is what makes "same path, same JSON" a tested property
rather than a docstring.
"""

import json

from django.contrib.auth.models import User
from django.test import Client, TestCase

from integrations.catalog import describe

from ..factories import mkproject


class IntegrationsCatalogTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ic_user', 'ic@test.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.client.force_login(self.user)
        self.path = f'/api/devtools/projects/{self.project.id}/integrations/catalog/'

    def test_the_route_serves_the_shared_catalog_byte_for_byte(self):
        r = self.client.get(self.path)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            json.dumps(r.json(), sort_keys=True), json.dumps(describe(), sort_keys=True)
        )
        self.assertIn('postgres', [e['id'] for e in r.json()['engines']])
        self.assertIn('sentry', [p['id'] for p in r.json()['presets']])

    def test_a_stranger_to_the_project_gets_404(self):
        stranger = Client()
        stranger.force_login(User.objects.create_user('ic_other', 'o@test.com', 'pw'))
        self.assertEqual(stranger.get(self.path).status_code, 404)

    def test_signed_out_is_refused(self):
        self.assertEqual(Client().get(self.path).status_code, 401)
