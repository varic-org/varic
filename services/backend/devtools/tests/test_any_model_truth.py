"""Selection is respected where it is made (R577–R579): a project runs on the AI it chose, its
own server included, and nothing — no default vendor, no key in this process's environment —
stands in for what was not chosen.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_any_model_truth
"""

import json
import os
from unittest.mock import patch

from django.test import override_settings, tag
from ninja.errors import HttpError

from agentbuilder import run_builder
from llm_core.providers import vendor_http

from .. import api, setup_models
from ..api.core_harness import NO_MODEL
from ..factories import give_anthropic, mkproject
from ..models import DevToolsHarness, DevToolsTicket, Project, ProjectCredential, ProjectRulebook
from . import test_runs_here as base

SERVER = 'https://gpu-01.acme.example'
MODEL = 'qwen3:8b'
OWN = f'endpoint/{MODEL}'
OPERATOR_KEY = 'sk-ant-api03-OPERATOR-key-in-this-process'


@tag('desktop')
@override_settings(SETUP_CAGE_ENABLED=True)
class _Project(base._Here):
    def ticket(self, project):
        return DevToolsTicket.objects.create(
            id='T-1', type='feature', prerequisites=[], what_to_do='do',
            acceptance_criteria=[], owner=self.user, project=project, status='ready',
        )  # fmt: skip

    def press_run(self, project):
        self.ticket(project)
        return self.client.post(f'/api/devtools/tickets/T-1/run/?project_id={project.id}')

    def setup(self, project):
        return self.client.post(
            f'/api/devtools/setup/capture/?project_id={project.id}',
            data=json.dumps({}),
            content_type='application/json',
        )

    def serve(self, project, verdict='ready'):
        cred, _ = ProjectCredential.objects.get_or_create(project=project)
        cred.endpoint = {
            'base_url': SERVER,
            'auth_token': '',
            'models': [MODEL],
            'checks': {'v': 2, 'models': {MODEL: {'verdict': verdict}}},
        }
        cred.save()

    def my_model(self):
        """What "My model" in the wizard creates: the harness on the server's tested model."""
        res = self.client.post(
            '/api/devtools/harnesses/',
            data=json.dumps(
                {
                    'name': f'My model · {MODEL}',
                    'worker_model': OWN,
                    'review_model': OWN,
                    'agent_models': {a: OWN for a in api.AGENT_MODEL_PERSONAS},
                }
            ),  # fmt: skip
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 200, res.content)
        return DevToolsHarness.objects.get(pk=res.json()['id'])


class NothingSelected(_Project):
    """No AI chosen and nothing connected: every surface says so, none runs Claude."""

    def test_no_harness_is_resolved_and_every_gate_refuses_by_name(self):
        project = self.here(name='Bare', access=Project.ModelAccess.API_KEY, harness=None)
        self.assertIsNone(api._harness_config(project))
        self.assertEqual(api._harness_providers(project), set())
        self.assertFalse(api._credentials_valid(project))
        self.assertFalse(api.scan_claimable(project))
        self.assertEqual(api._ticket_refusal(project), NO_MODEL)
        res = self.press_run(project)
        self.assertEqual(res.status_code, 409, res.content)
        self.assertEqual(res.json()['detail'], NO_MODEL)
        self.assertEqual(self.setup(project).json()['detail'], NO_MODEL)

    def test_the_checklist_asks_for_an_ai_and_never_for_claude(self):
        project = self.here(name='Bare', access=Project.ModelAccess.API_KEY, harness=None)
        _, steps = self.steps(project)
        self.assertEqual(steps['credentials']['title'], 'Choose this project’s AI')
        self.assertNotIn('Claude', json.dumps(steps))

    def test_a_create_with_no_ai_is_not_put_on_the_claude_subscription(self):
        res = self.client.post(
            '/api/devtools/projects/',
            data=json.dumps({'name': 'N', 'github_repo': '', 'execution_mode': 'local'}),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(Project.objects.get(pk=res.json()['id']).model_access, 'api_key')


class OnItsOwnServer(_Project):
    """A My model project: its server is a provider, it is never asked for Claude, and
    tickets, setup and the scan all run on the server model once it passed Test server."""

    def setUp(self):
        super().setUp()
        self.project = self.here(name='Own', access=Project.ModelAccess.API_KEY)
        ProjectRulebook.objects.create(project=self.project, scan_state='pending')
        self.serve(self.project)
        self.project.harness = self.my_model()
        self.project.save()

    def test_the_harness_holds_the_server_model_in_every_role(self):
        cfg = api._harness_config(self.project)
        self.assertEqual((cfg['worker_model'], cfg['review_model']), (OWN, OWN))
        self.assertEqual(api._scan_agent_models(self.project)['auditor'], OWN)
        self.assertEqual(api._harness_providers(self.project), {'endpoint'})

    def test_the_server_is_the_credential_once_its_model_tested_ready(self):
        self.assertTrue(api._credentials_valid(self.project))
        status = api._credential_status_out(self.project)
        self.assertTrue(status.endpoint_ready)
        self.assertEqual(status.harness_providers, ['endpoint'])
        self.serve(self.project, verdict='not_ready')
        self.assertFalse(api._credentials_valid(Project.objects.get(pk=self.project.pk)))

    def test_the_checklist_names_your_server_and_never_claude(self):
        _, steps = self.steps(self.project)
        self.assertEqual(steps['credentials']['title'], 'Your server')
        self.assertEqual(steps['credentials']['state'], 'done')
        self.assertNotIn('own server', steps['setup'].get('reason') or '')
        self.assertNotIn('own server', steps['rulebook'].get('detail') or '')
        self.assertNotIn('Claude', json.dumps(steps))
        self.assertNotIn('Anthropic', json.dumps(steps))

    def test_tickets_and_the_scan_run_on_the_server_model_once_it_passed_test_server(self):
        self.assertEqual(api._ticket_refusal(self.project), '')
        res = self.press_run(self.project)
        self.assertLess(res.status_code, 300, res.content)
        self.assertTrue(api.scan_claimable(self.project))
        self.serve(self.project, verdict='not_ready')
        project = Project.objects.get(pk=self.project.pk)
        self.assertFalse(api.scan_claimable(project))
        self.assertFalse(api._credentials_valid(project))

    def test_setup_runs_on_the_server_model_once_it_passed_test_server(self):
        res = self.setup(self.project)
        self.assertLess(res.status_code, 300, res.content)
        self.assertEqual(setup_models.server_missing(self.project), '')
        self.serve(self.project, verdict='not_ready')
        project = Project.objects.get(pk=self.project.pk)
        self.assertIn("hasn't passed Test server", setup_models.server_missing(project))


@tag('desktop')
class TheOperatorsKeyNeverPays(_Project):
    """R577: a vendor key in this process's environment never serves a project's request."""

    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, {'ANTHROPIC_API_KEY': OPERATOR_KEY})
        env.start()
        self.addCleanup(env.stop)

    def test_a_project_with_no_key_of_its_own_is_refused_on_every_plane(self):
        for mode in (Project.ExecutionMode.CLOUD, Project.ExecutionMode.LOCAL):
            project = mkproject(owner=self.user, name=f'K-{mode}', execution_mode=mode)
            with self.assertRaises(HttpError) as caught:
                api._resolve_anthropic_key(project)
            self.assertEqual(caught.exception.status_code, 400)
            self.assertIsNone(run_builder._anthropic_key(project))
            self.assertEqual(api._anthropic_source(project), '')

    def test_the_projects_own_key_is_the_one_spent(self):
        project = mkproject(owner=self.user, name='Owned', execution_mode='cloud')
        give_anthropic(project, 'sk-ant-api03-PROJECT-own')
        self.assertEqual(api._resolve_anthropic_key(project), 'sk-ant-api03-PROJECT-own')

    def test_the_sdk_is_never_left_to_read_the_environment(self):
        with self.assertRaises(ValueError):
            vendor_http.anthropic_client('')
