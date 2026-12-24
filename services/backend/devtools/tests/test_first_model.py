"""The first connect chooses the model for the holder it landed on: a key -> its provider's first
catalog model; a server -> the model its Test passed. A model someone set is never replaced;
removing the provider leaves it as is.

    infra/scripts/backend_tests.sh devtools.tests.test_first_model
"""

from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase

from .. import api, first_model, model_catalog_gen, workspace_keys
from ..factories import mkproject, workspace_for

FIRST_OPENAI = model_catalog_gen.models_for_provider('openai')[0]['id']
FIRST_CLAUDE = model_catalog_gen.models_for_provider('anthropic')[0]['id']


class FirstConnect(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.client.force_login(self.user)
        self.ws = workspace_for(self.user)
        self.keys = f'/api/devtools/workspaces/{self.ws.id}/ai-keys/'
        vendor = mock.patch.object(workspace_keys.agent_models, 'fetch', return_value=[])
        vendor.start()
        self.addCleanup(vendor.stop)

    def put_key(self, provider='openai'):
        return self.client.put(
            self.keys, {'provider': provider, 'key': 'sk-x'}, content_type='application/json'
        )

    def test_a_workspace_key_sets_the_workspaces_model(self):
        r = self.put_key()
        self.assertEqual(r.status_code, 200, r.content)
        self.ws.refresh_from_db()
        self.assertEqual(self.ws.model, FIRST_OPENAI)

    def test_a_model_already_set_is_never_replaced_and_removing_the_key_leaves_it(self):
        self.ws.model = FIRST_CLAUDE
        self.ws.save()
        self.put_key()
        self.client.delete(f'{self.keys}openai/')
        self.ws.refresh_from_db()
        self.assertEqual(self.ws.model, FIRST_CLAUDE)

    def test_a_second_connect_keeps_the_first_choice(self):
        self.put_key('openai')
        self.put_key('google')
        self.assertEqual(type(self.ws).objects.get(pk=self.ws.pk).model, FIRST_OPENAI)

    def test_a_projects_own_key_sets_the_projects_model_when_it_has_none(self):
        project = mkproject(name='P', owner=self.user, model='')
        set_one = mkproject(name='Q', owner=self.user)
        for p in (project, set_one):
            with mock.patch.object(api, '_revalidate_credential'):
                self.client.put(f'/api/devtools/projects/{p.id}/credentials/',
                                {'provider_keys': {'openai': 'sk-p'}},
                                content_type='application/json')  # fmt: skip
        project.refresh_from_db()
        set_one.refresh_from_db()
        self.assertEqual(project.model, FIRST_OPENAI)
        self.assertNotEqual(set_one.model, FIRST_OPENAI)

    def test_a_gateway_lists_no_model_so_nothing_is_picked_for_it(self):
        with mock.patch.object(workspace_keys.vendor_keys, 'check', return_value={'ok': True}):
            self.client.put(self.keys, {'provider': 'openrouter', 'key': 'sk-or-x'},
                            content_type='application/json')  # fmt: skip
        self.ws.refresh_from_db()
        self.assertEqual(self.ws.model, '')

    def test_the_wizards_several_keys_at_once_pick_from_the_first(self):
        self.client.put(self.keys, {'keys': {'google': 'g', 'openai': 'o'}},
                        content_type='application/json')  # fmt: skip
        self.ws.refresh_from_db()
        self.assertEqual(self.ws.model, model_catalog_gen.models_for_provider('google')[0]['id'])

    def test_a_claude_key_on_its_own_field_picks_claude(self):
        project = mkproject(name='P', owner=self.user, model='')
        with mock.patch.object(api, '_revalidate_credential'):
            self.client.put(f'/api/devtools/projects/{project.id}/credentials/',
                            {'anthropic_key': 'sk-ant-api03-x'}, content_type='application/json')  # fmt: skip
        project.refresh_from_db()
        self.assertEqual(project.model, FIRST_CLAUDE)


class ModelFor(TestCase):
    STORED = {
        'models': ['x', 'q'],
        'checks': {'v': 2, 'models': {'q': {'verdict': 'ready'}, 'x': {'verdict': 'failed'}}},
    }

    def test_the_model_its_test_passed_first_else_the_first_that_passed(self):
        self.assertEqual(first_model.model_for('endpoint', self.STORED, 'q'), 'endpoint/q')
        self.assertEqual(first_model.model_for('endpoint', self.STORED, 'x'), 'endpoint/q')
        self.assertEqual(
            first_model.model_for('endpoint', {'models': ['x'], 'checks': {}}, 'x'), ''
        )

    def test_a_key_or_sign_in_runs_its_providers_first_catalog_model(self):
        self.assertEqual(first_model.model_for('openai'), FIRST_OPENAI)
        self.assertEqual(first_model.model_for('chatgpt'), FIRST_OPENAI)
        self.assertEqual(first_model.model_for('subscription'), FIRST_CLAUDE)
