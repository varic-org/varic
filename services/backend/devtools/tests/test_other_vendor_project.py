"""A project on this computer whose AI is not Claude is not described as a Claude one.

`model_access` is how a project pays for CLAUDE. A ChatGPT project created without naming
it was stored as `subscription`, and its checklist read "Connect Claude · Claude
subscription · Not connected" although nothing it runs is Claude's.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_other_vendor_project
"""

import json

from django.test import tag

from ..models import DevToolsTicket, Project, ProjectCredential
from .test_runs_here import LOCAL, _Here


@tag('desktop')
class AChatGptProjectOnThisComputer(_Here):
    def credentials_step(self, project):
        _, steps = self.steps(project)
        return [steps['credentials'][k] for k in ('state', 'title', 'detail')]

    def test_its_checklist_step_names_the_vendor_it_runs_on(self):
        project = self.here(name='gpt', harness_id='codex', access='api_key')
        self.assertEqual(
            self.credentials_step(project), ['todo', 'Connect OpenAI', 'API key · Not connected']
        )
        ProjectCredential.objects.create(project=project, extra_provider_keys={'openai': 'sk-x'})
        self.assertEqual(
            self.credentials_step(project),
            ['done', 'OpenAI', 'API key · Saved — no check for this one'],
        )

    def test_a_two_vendor_crew_names_every_vendor_it_needs(self):
        """ "Claude + Gemini" listed only Claude (2026-10-06)."""
        from ..factories import give_anthropic

        project = self.here(name='crew', harness_id='claude_gemini', access='api_key')
        self.assertEqual(
            self.credentials_step(project),
            ['todo', 'Connect Claude and Google Gemini', 'API key · Not connected'],
        )
        give_anthropic(project)
        self.assertEqual(
            self.credentials_step(project),
            ['todo', 'Connect Google Gemini', 'API key · Not connected'],
        )
        ProjectCredential.objects.create(project=project, extra_provider_keys={'google': 'g-x'})
        self.assertEqual(
            self.credentials_step(project),
            ['done', 'Claude and Google Gemini', 'API key · Working'],
        )

    def test_a_claude_project_keeps_its_step(self):
        Project.objects.filter(pk=self.project.pk).update(harness_id='claude')
        self.assertEqual(
            self.credentials_step(self.project),
            ['todo', 'Connect Claude', 'Claude subscription · Not connected'],
        )

    def create(self, **body):
        res = self.client.post(
            '/api/devtools/projects/',
            data=json.dumps(
                {'name': 'new', 'execution_mode': LOCAL, 'repo_path': str(self.repo), **body}
            ),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()

    def test_created_without_naming_it_a_chatgpt_project_is_not_on_a_claude_subscription(self):
        Project.objects.all().delete()  # one project per folder
        self.assertEqual(self.create(harness_id='codex')['model_access'], 'api_key')

    def test_a_claude_project_created_the_same_way_still_is(self):
        Project.objects.all().delete()
        self.assertEqual(self.create(harness_id='claude')['model_access'], 'subscription')


@tag('desktop')
class TheLightTicketListTests(_Here):
    def test_the_board_can_ask_for_tickets_without_their_markdown(self):
        DevToolsTicket.objects.create(
            id='S1-001',
            agent='',
            type='feature',
            status='todo',
            prerequisites=[],
            what_to_do='do',
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=self.project,
        )
        url = f'/api/devtools/tickets/?project_id={self.project.id}'
        (full,) = self.client.get(url).json()
        (light,) = self.client.get(url + '&light=true').json()
        self.assertIn('## What to do', full['raw_markdown'])
        self.assertEqual(light['raw_markdown'], '')
        self.assertEqual({**full, 'raw_markdown': ''}, light)
