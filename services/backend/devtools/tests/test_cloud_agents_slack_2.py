"""A Slack router routes across its workspace -- the scope the trigger form validates a route
against: a route to an agent with no project, or in another project of the workspace, fires.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_cloud_agents_slack_2
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from unittest import mock  # noqa: E402

from django.utils import timezone  # noqa: E402

from devtools.factories import attach_box, mkproject  # noqa: E402
from devtools.models import AgentTurn, ProjectCredential, WorkspaceCredential  # noqa: E402
from devtools.tests.test_cloud_agents_slack import SlackCase  # noqa: E402


class SlackRouterScopeTests(SlackCase):
    def test_a_route_to_an_agent_without_a_project_or_in_another_project_fires(self):
        ws = self.project.workspace
        ws.default_box = self.box
        ws.save(update_fields=['default_box'])
        WorkspaceCredential.objects.create(workspace=ws, extra_provider_keys={'openrouter': 'k'})
        solo = self.post('/api/agents/', {'name': 'Solo', 'workspace_id': ws.id,
                                          'provider': 'openrouter', 'model': 'acme/m:free'}).json()  # fmt: skip
        other = mkproject(name='Q', owner=self.user, github_repo='o/q', execution_mode='cloud')
        cred = ProjectCredential(project=other)
        cred.extra_provider_keys = {'openrouter': 'k'}
        cred.save()
        attach_box(other, work_kinds=['agents'], last_seen_at=timezone.now())
        theirs = self.post('/api/agents/', {'name': 'Theirs', 'project_id': other.id,
                                            'provider': 'openrouter', 'model': 'acme/m:free'}).json()  # fmt: skip
        routes = [{'name': 'Solo', 'agent_id': solo['id']},
                  {'name': 'Theirs', 'agent_id': theirs['id']}]  # fmt: skip
        self.trigger('router', routes=routes, model='acme/m:free')
        answers = iter(['{"route": 1, "confidence": 0.9}', '{"route": 2, "confidence": 0.9}'])
        with mock.patch(
            'llm_core.providers.vendor_complete.complete',
            side_effect=lambda *a, **k: mock.Mock(text=next(answers)),
        ):
            self.mention(ts='1.0', text='<@UBOT> anything for Solo?')
            self.mention(ts='2.0', text='<@UBOT> anything in Q?')
        self.assertEqual([t.agent_id for t in AgentTurn.objects.order_by('id')],
                         [solo['id'], theirs['id']])  # fmt: skip
        self.assertEqual([p for p in self.posts if 'could not' in p[1]], [])
