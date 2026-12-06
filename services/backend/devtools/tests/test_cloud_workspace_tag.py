"""Local projects and just-me agents belong to the hosted workspace that was active when they
were made, and are listed only under it.

The tag is the hosted workspace's id, stored on this computer only; the page never sends
it. Rows made before any workspace was pushed are adopted by the first push. Hosted has no
tag and no filter.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_cloud_workspace_tag
"""

from unittest import skipIf, skipUnless

from django.conf import settings
from django.test import override_settings, tag

from .. import provider_models, team_link
from ..models import Agent, Project
from .test_local_box import _Create

TOKEN = getattr(settings, 'VARIC_HOST_TOKEN', '')


def switch_to(workspace_id):
    team_link.push({'id': workspace_id, 'name': f'W{workspace_id}'}, None, 'offline')


class _Tagged(_Create):
    def setUp(self):
        super().setUp()
        team_link.forget()
        self.addCleanup(team_link.forget)

    def listed(self):
        return [row['id'] for row in self.client.get('/api/devtools/projects/').json()]

    def agents_listed(self):
        return [row['id'] for row in self.client.get('/api/agents/').json()]

    def new_agent(self, name, project_id=None):
        res = self.client.post(
            '/api/agents/',
            {'name': name, 'project_id': project_id},
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()['id']


@tag('desktop')
@skipUnless(TOKEN, 'desktop profile only')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class OnTheDesktop(_Tagged):
    def test_a_project_is_listed_only_under_the_workspace_it_was_made_in(self):
        switch_to(7)
        acme = self.create(repo_path=str(self.repo)).json()['id']
        self.assertEqual(Project.objects.get(pk=acme).cloud_workspace_id, 7)
        switch_to(8)
        self.assertEqual(self.listed(), [])
        other = self.create(name='Other', repo_path=str(self.repo)).json()['id']
        self.assertEqual(self.listed(), [other])
        switch_to(7)
        self.assertEqual(self.listed(), [acme])

    def test_the_page_cannot_choose_the_tag(self):
        switch_to(7)
        pid = self.create(repo_path=str(self.repo), cloud_workspace_id=8).json()['id']
        self.assertEqual(Project.objects.get(pk=pid).cloud_workspace_id, 7)

    def test_rows_made_before_any_workspace_are_adopted_by_the_first_push(self):
        pid = self.create(repo_path=str(self.repo)).json()['id']
        aid = self.new_agent('Helper')
        self.assertEqual(self.listed(), [pid])
        res = self.client_class().post(
            '/api/devtools/host/team-pass/',
            {'workspace': {'id': 7, 'name': 'Acme'}, 'pass': None, 'reason': 'offline'},
            content_type='application/json',
            HTTP_X_VARIC_HOST_TOKEN=TOKEN,
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(Project.objects.get(pk=pid).cloud_workspace_id, 7)
        self.assertEqual(Agent.objects.get(pk=aid).cloud_workspace_id, 7)
        self.assertEqual(self.listed(), [pid])
        self.assertIn(aid, self.agents_listed())
        switch_to(8)
        self.assertEqual(self.listed(), [])
        self.assertNotIn(aid, self.agents_listed())

    def test_a_model_used_before_any_workspace_stays_used_before_after_the_first_push(self):
        pid = self.create(repo_path=str(self.repo)).json()['id']
        ws = Project.objects.get(pk=pid).workspace
        provider_models.record_use(ws, 'openrouter', 'anthropic/claude-x')
        self.assertEqual(
            [u['id'] for u in provider_models.used(ws, 'openrouter')], ['anthropic/claude-x']
        )
        self.client_class().post(
            '/api/devtools/host/team-pass/',
            {'workspace': {'id': 7, 'name': 'Acme'}, 'pass': None, 'reason': 'offline'},
            content_type='application/json',
            HTTP_X_VARIC_HOST_TOKEN=TOKEN,
        )
        self.assertEqual(
            [u['id'] for u in provider_models.used(ws, 'openrouter')], ['anthropic/claude-x']
        )

    def test_a_later_push_never_adopts_what_was_made_signed_out(self):
        push = lambda ws: self.client_class().post(  # noqa: E731
            '/api/devtools/host/team-pass/',
            {'workspace': {'id': ws, 'name': f'W{ws}'}, 'pass': None, 'reason': 'offline'},
            content_type='application/json', HTTP_X_VARIC_HOST_TOKEN=TOKEN,
        )  # fmt: skip
        self.assertEqual(push(7).status_code, 200)
        mine = self.create(repo_path=str(self.repo)).json()['id']
        team_link.forget()
        loose = self.create(name='Signed out', repo_path=str(self.repo)).json()['id']
        self.assertEqual(push(8).status_code, 200)
        self.assertEqual(Project.objects.get(pk=mine).cloud_workspace_id, 7)
        self.assertIsNone(Project.objects.get(pk=loose).cloud_workspace_id)

    def test_an_agent_takes_its_projects_workspace_or_the_active_one(self):
        switch_to(7)
        pid = self.create(repo_path=str(self.repo)).json()['id']
        on_project = self.new_agent('On it', pid)
        switch_to(8)
        loose = self.new_agent('Loose')
        self.assertEqual(Agent.objects.get(pk=on_project).cloud_workspace_id, 7)
        self.assertEqual(Agent.objects.get(pk=loose).cloud_workspace_id, 8)
        self.assertIn(loose, self.agents_listed())
        self.assertNotIn(on_project, self.agents_listed())


@skipIf(TOKEN, 'hosted profile only')
class OnHosted(_Tagged):
    def test_nothing_is_tagged_or_filtered(self):
        switch_to(7)
        res = self.create(
            name='Cloud', execution_mode='cloud', github_repo='https://github.com/o/r'
        )
        pid = res.json()['id']
        self.assertIsNone(Project.objects.get(pk=pid).cloud_workspace_id)
        self.assertEqual(self.listed(), [pid])
        aid = self.new_agent('Team')
        self.assertIsNone(Agent.objects.get(pk=aid).cloud_workspace_id)
        self.assertIn(aid, self.agents_listed())
