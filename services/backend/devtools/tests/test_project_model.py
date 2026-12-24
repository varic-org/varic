"""One stored model per project and per workspace: set at create and by PATCH, refused when no
run path knows it, and served on `GET /models/` as the model every picker opens on -- the
project's, else its workspace's; with no project, the workspace's.

    infra/scripts/backend_tests.sh devtools.tests.test_project_model
"""

import json

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from .. import ai_model, api, model_catalog_gen
from ..factories import give_anthropic, mkproject, workspace_for
from ..models import Project
from .test_local_box import _Create

SONNET = model_catalog_gen.model_for_tier('mid', 'anthropic')
TERRA = model_catalog_gen.model_for_tier('mid', 'openai')


class ProjectModel(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('pm', 'pm@t.com', 'pw')
        self.client.force_login(self.user)
        self.ws = workspace_for(self.user)

    def patch(self, url, body):
        return self.client.patch(url, json.dumps(body), content_type='application/json')

    def models(self, **params):
        return self.client.get('/api/devtools/models/', params).json()

    def test_patch_sets_clears_and_refuses_an_unknown_model(self):
        project = mkproject(name='P', owner=self.user)
        url = f'/api/devtools/projects/{project.id}/'
        self.assertEqual(self.patch(url, {'model': TERRA}).json()['model'], TERRA)
        self.assertEqual(self.patch(url, {'model': 'endpoint/qwen3:8b'}).status_code, 200)
        refused = self.patch(url, {'model': 'not a model'})
        self.assertEqual(refused.status_code, 400)
        self.assertIn('Unknown model', refused.json()['detail'])
        self.assertEqual(self.patch(url, {'model': ''}).json()['model'], '')

    def test_the_workspace_model_is_set_by_patch_and_shown(self):
        res = self.patch(f'/api/devtools/workspaces/{self.ws.id}/', {'model': TERRA})
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()['model'], TERRA)
        listed = self.models(workspace_id=self.ws.id)
        self.assertEqual((listed['model'], listed['ai_chosen']), (TERRA, True))

    def test_pickers_open_on_the_projects_model_else_the_workspaces(self):
        own = mkproject(name='Own', owner=self.user, model=TERRA)
        inherits = mkproject(name='Inherits', owner=self.user, model='')
        self.assertEqual(self.models(project_id=own.id)['model'], TERRA)
        self.assertEqual(self.models(project_id=inherits.id)['ai_chosen'], False)
        self.ws.model = SONNET
        self.ws.save()
        self.assertEqual(self.models(project_id=inherits.id)['model'], SONNET)
        self.assertEqual(ai_model.of(Project.objects.get(pk=inherits.pk)), SONNET)

    def test_chat_opens_on_the_projects_model_when_it_answers(self):
        project = mkproject(name='P', owner=self.user, github_repo='o/r', model=SONNET)
        give_anthropic(project, validated=True)
        listed = self.models(project_id=project.id)
        self.assertEqual(listed['chat_default_model'], SONNET)
        self.assertEqual(api.chat_default_model(Project.objects.get(pk=project.pk)), SONNET)
        self.assertNotIn('harnesses', listed)

    def test_background_calls_take_the_cheap_tier_of_the_models_provider(self):
        from .. import utility_llm

        project = mkproject(name='P', owner=self.user, model=TERRA)
        self.assertEqual(
            utility_llm.model_at(project, 'cheap'),
            model_catalog_gen.model_for_tier('cheap', 'openai'),
        )
        self.assertEqual(
            ai_model.scan_model(project), model_catalog_gen.model_for('scan', ['openai'])
        )


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class CreateWithModel(_Create):
    def test_create_stores_the_model_it_was_given_and_refuses_an_unknown_one(self):
        res = self.create(repo_path=str(self.repo), model=TERRA)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(Project.objects.get(pk=res.json()['id']).model, TERRA)
        refused = self.create(name='Other', repo_path=str(self.repo), model='nope nope')
        self.assertEqual(refused.status_code, 400)
        self.assertFalse(Project.objects.filter(name='Other').exists())
