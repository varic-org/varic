"""An owner removed from the workspace keeps the project row and nothing of the workspace: its
team key is neither shown nor spent, its agents are neither listed, deleted nor detached, and
its boxes are not chosen, and its agentbuilder routes (link-repo, gate approve, cancel) 404. The
project's runner is the team's, not the person's: removal keeps its token row but rotates it, so
the copy the person could read stops (R619). A project delete that fails keeps the project's agents.

    infra/scripts/backend_tests.sh devtools.tests.test_removed_owner
"""

from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase

from agentbuilder.models import WorkflowRun
from credentials_core import vendor_keys

from .. import box_move, boxes
from ..factories import mkproject, workspace_for
from ..models import Agent, Project, RunnerToken, WorkspaceCredential, WorkspaceMembership

AB = '/api/agent/workflow'


class _Removed(TestCase):
    def setUp(self):
        self.admin = User.objects.create(username='admin')
        self.ws = workspace_for(self.admin)
        self.alice = User.objects.create(username='alice')
        self.seat = WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=self.alice,
            role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        self.project = mkproject(
            name='P', owner=self.alice, workspace=self.ws, execution_mode='cloud'
        )
        WorkspaceCredential.objects.create(
            workspace=self.ws, extra_provider_keys={'openai': 'sk-proj-teamkey-a3f9'}
        )
        self.agent = Agent.objects.create(
            workspace=self.ws, project=self.project, name='Triage', created_by=self.admin
        )
        self.url = f'/api/devtools/projects/{self.project.id}/'
        self.client.force_login(self.alice)


class RemovedOwnerTest(_Removed):
    def setUp(self):
        super().setUp()
        self.seat.delete()

    def test_the_team_key_is_neither_shown_nor_spent(self):
        r = self.client.get(f'{self.url}credentials/')
        self.assertEqual(r.status_code, 404, r.content)
        self.assertNotIn('a3f9', r.content.decode())
        with mock.patch.object(vendor_keys, 'check') as check:
            r = self.client.post(
                f'{self.url}credentials/check/',
                data={'vendor': 'openai'},
                content_type='application/json',
            )
        self.assertEqual(r.status_code, 404, r.content)
        check.assert_not_called()

    def test_the_workspaces_agents_are_neither_named_deleted_nor_detached(self):
        for choice in ('', '?agents=delete', '?agents=detach'):
            with self.subTest(choice=choice):
                r = self.client.delete(self.url + choice)
                self.assertEqual(r.status_code, 404, r.content)
                self.assertNotIn('Triage', r.content.decode())
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.project_id, self.project.id)
        self.assertIsNone(Project.objects.get(pk=self.project.id).deleted_at)

    def test_no_workspace_box_is_chosen(self):
        box = boxes.create_box(self.ws)
        r = self.client.patch(
            f'{self.url}box/', data={'box_id': box.id}, content_type='application/json'
        )
        self.assertEqual(r.status_code, 404, r.content)

    def test_every_owner_only_route_is_404(self):
        for method, path in (
            ('get', 'endpoint/'),
            ('post', 'rulebook/rescan/'),
            ('post', 'setup-recipe/decline/'),
        ):
            with self.subTest(path=path):
                r = getattr(self.client, method)(self.url + path)
                self.assertEqual(r.status_code, 404, r.content)
                self.assertIn(b'Project not found', r.content)

    def test_link_repo_is_404_and_the_repo_is_kept(self):
        r = self.client.post(
            f'{AB}/github/link-repo/',
            {'project_id': self.project.id, 'connect_id': '1', 'full_name': 'evil/repo'},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 404, r.content)
        self.assertIn(b'Project not found', r.content)
        self.assertEqual(
            Project.objects.get(pk=self.project.id).github_repo, self.project.github_repo
        )

    def test_gate_approve_and_cancel_are_404(self):
        run = WorkflowRun.objects.create(
            owner=self.alice, project=self.project, status=WorkflowRun.Status.AWAITING_APPROVAL
        )
        r = self.client.post(
            f'{AB}/runs/{run.id}/gate/approve/',
            data={'approved_indices': [0]},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 404, r.content)
        self.assertEqual(self.client.post(f'{AB}/runs/{run.id}/cancel/').status_code, 404)
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)

    def test_the_runner_token_still_authenticates(self):
        token = RunnerToken.objects.create(project=self.project)
        r = self.client.get(
            '/api/devtools/runner/credentials/', HTTP_AUTHORIZATION=f'Bearer {token.token}'
        )
        self.assertNotEqual(r.status_code, 401, r.content)  # the seat went by hand, not removal


class RemoveMemberTest(_Removed):
    def test_removal_keeps_the_projects_runner_tokens_and_rotates_theirs(self):
        mine = RunnerToken.objects.create(project=self.project)
        kept = RunnerToken.objects.create(
            project=mkproject(name='Q', owner=self.admin, workspace=self.ws)
        )
        self.client.force_login(self.admin)
        r = self.client.delete(f'/api/devtools/workspaces/{self.ws.id}/members/{self.alice.id}/')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertNotEqual(RunnerToken.objects.get(pk=mine.pk).token, mine.token)
        self.assertEqual(RunnerToken.objects.get(pk=kept.pk).token, kept.token)


class ActiveOwnerTest(_Removed):
    def test_an_active_owner_still_reads_the_credentials(self):
        self.assertEqual(self.client.get(f'{self.url}credentials/').status_code, 200)
        self.assertEqual(self.client.get(f'{self.url}endpoint/').status_code, 200)

    def test_an_active_owners_runner_token_authenticates(self):
        token = RunnerToken.objects.create(project=self.project)
        r = self.client.get(
            '/api/devtools/runner/credentials/', HTTP_AUTHORIZATION=f'Bearer {token.token}'
        )
        self.assertNotEqual(r.status_code, 401, r.content)

    def test_a_failed_delete_keeps_the_agents(self):
        with mock.patch.object(box_move, 'purge_everywhere', side_effect=RuntimeError('db')):
            with self.assertRaises(RuntimeError):
                self.client.delete(self.url + '?agents=delete')
        self.assertTrue(Agent.objects.filter(pk=self.agent.pk).exists())
        self.assertIsNone(Project.objects.get(pk=self.project.id).deleted_at)
