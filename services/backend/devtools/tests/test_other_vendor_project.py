"""A project on this computer whose AI is not Claude is not described as a Claude one.

`model_access` is how a project pays for CLAUDE. A GPT project created without naming
it was stored as `subscription`, and its checklist read "Connect Claude · Claude
subscription · Not connected" although nothing it runs is Claude's.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_other_vendor_project
"""

import json

from django.test import tag

from ..factories import vendor_model
from ..models import Project, ProjectCredential
from .test_runs_here import _Here


@tag('desktop')
class AGptProjectOnThisComputer(_Here):
    def credentials_step(self, project):
        _, steps = self.steps(project)
        return [steps['credentials'][k] for k in ('state', 'title', 'detail')]

    def test_its_checklist_step_names_the_vendor_it_runs_on(self):
        project = self.here(name='gpt', model=vendor_model('openai'), access='api_key')
        self.assertEqual(
            self.credentials_step(project), ['todo', 'Connect OpenAI', 'API key · Not connected']
        )
        ProjectCredential.objects.create(project=project, extra_provider_keys={'openai': 'sk-x'})
        self.assertEqual(
            self.credentials_step(project),
            ['done', 'OpenAI', 'API key · Saved — no check for this one'],
        )

    def test_a_claude_project_keeps_its_step(self):
        Project.objects.filter(pk=self.project.pk).update(model=vendor_model('anthropic'))
        self.assertEqual(
            self.credentials_step(self.project),
            ['todo', 'Connect Claude', 'Claude subscription · Not connected'],
        )

    def create(self, **body):
        res = self.client.post(
            '/api/devtools/projects/',
            data=json.dumps({'name': 'new', 'repo_path': str(self.repo), **body}),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()

    def test_created_without_naming_it_a_gpt_project_is_not_on_a_claude_subscription(self):
        Project.objects.all().delete()  # one project per folder
        self.assertEqual(self.create(model=vendor_model('openai'))['model_access'], 'api_key')

    def test_a_claude_project_created_the_same_way_still_is(self):
        Project.objects.all().delete()
        self.assertEqual(
            self.create(model=vendor_model('anthropic'))['model_access'], 'subscription'
        )
