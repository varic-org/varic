"""A project whose owner left is the team's, never orphaned: a workspace admin manages it, its
runner still ships, and its agents still run. A plain member still cannot manage it, and the
removed owner still reaches nothing.

    infra/scripts/backend_tests.sh devtools.tests.test_removed_owner_2
"""

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from ..factories import attach_box, mkproject, workspace_for
from ..models import (
    HostWork,
    Project,
    ProjectCredential,
    RunnerToken,
    RunSession,
    WorkspaceMembership,
)


class _OwnerLeft(TestCase):
    def setUp(self):
        self.admin = User.objects.create(username='admin')
        self.ws = workspace_for(self.admin)
        self.alice = User.objects.create(username='alice', email='alice@t.com')
        self.bob = User.objects.create(username='bob')
        seats = {}
        for user in (self.alice, self.bob):
            seats[user] = WorkspaceMembership.objects.create(
                workspace=self.ws,
                user=user,
                role=WorkspaceMembership.Role.MEMBER,
                status=WorkspaceMembership.Status.ACTIVE,
            )
        self.project = mkproject(
            name='P', owner=self.alice, workspace=self.ws, github_repo='o/r', execution_mode='cloud'
        )
        self.alice_seat = seats[self.alice]
        self.url = f'/api/devtools/projects/{self.project.id}/'

    def leave(self):
        self.client.force_login(self.admin)
        r = self.client.delete(f'/api/devtools/workspaces/{self.ws.id}/members/{self.alice.id}/')
        self.assertEqual(r.status_code, 200, r.content)


class AdminManagesTest(_OwnerLeft):
    def setUp(self):
        super().setUp()
        self.leave()

    def _patch(self):
        return self.client.patch(self.url, data={'name': 'Q'}, content_type='application/json')

    def test_an_admin_opens_and_patches_it(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(f'{self.url}endpoint/').status_code, 200)
        self.assertEqual(self.client.get(f'{self.url}credentials/').status_code, 200)
        r = self._patch()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Project.objects.get(pk=self.project.pk).name, 'Q')
        self.assertTrue(self.client.get(self.url).json()['is_owner'])

    def test_an_admin_deletes_it(self):
        self.client.force_login(self.admin)
        r = self.client.delete(self.url)
        self.assertEqual(r.status_code, 204, r.content)
        self.assertIsNotNone(Project.objects.get(pk=self.project.pk).deleted_at)

    def test_a_plain_member_still_cannot(self):
        self.client.force_login(self.bob)
        self.assertEqual(self._patch().status_code, 404)
        self.assertEqual(self.client.delete(self.url).status_code, 404)
        self.assertEqual(self.client.get(f'{self.url}endpoint/').status_code, 404)
        self.assertFalse(self.client.get(self.url).json()['is_owner'])
        self.assertEqual(Project.objects.get(pk=self.project.pk).name, 'P')

    def test_the_removed_owner_still_gets_404(self):
        self.client.force_login(self.alice)
        self.assertEqual(self._patch().status_code, 404)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_a_removed_admin_manages_nothing(self):
        other = User.objects.create(username='carol')
        WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=other,
            role=WorkspaceMembership.Role.ADMIN,
            status=WorkspaceMembership.Status.SUSPENDED,
        )
        self.client.force_login(other)
        self.assertEqual(self._patch().status_code, 404)


class RunnerShipsTest(_OwnerLeft):
    def test_a_ship_completes_after_the_owner_left(self):
        old = RunnerToken.objects.create(project=self.project).token
        stream = RunSession.objects.create(
            owner=self.alice,
            project=self.project,
            name='A',
            auto_close=False,
            status=RunSession.Status.ACTIVE,
            merge_state=RunSession.MergeState.SHIPPING,
            base_branch='runner/stream-a',
        )
        self.leave()
        token = RunnerToken.objects.get(project=self.project).token  # rotated: R619
        self.assertNotEqual(token, old)
        auth = {'HTTP_AUTHORIZATION': f'Bearer {token}'}
        op = self.client.get('/api/devtools/runner/next-merge-op/', **auth)
        self.assertEqual(op.status_code, 200, op.content)
        self.assertEqual(op.json()['op'], 'ship')
        r = self.client.post(
            '/api/devtools/runner/merge-op-result/',
            data={'stream_id': stream.id, 'op': 'ship', 'outcome': 'shipped', 'last_main_sha': 's'},
            content_type='application/json',
            **auth,
        )
        self.assertEqual(r.status_code, 200, r.content)
        stream.refresh_from_db()
        self.assertEqual(stream.merge_state, RunSession.MergeState.SHIPPED)


class AgentKeepsRunningTest(_OwnerLeft):
    def test_an_agent_of_a_removed_creator_still_runs(self):
        cred = ProjectCredential(project=self.project)
        cred.extra_provider_keys = {'openrouter': 'sk-or-test'}
        cred.save()
        box = attach_box(self.project, work_kinds=['setup', 'agents'], last_seen_at=timezone.now())
        self.client.force_login(self.alice)
        r = self.client.post(
            '/api/agents/',
            data={
                'name': 'Helper',
                'project_id': self.project.id,
                'provider': 'openrouter',
                'model': 'acme/m:free',
            },
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 200, r.content)
        agent_id = r.json()['id']
        self.leave()
        r = self.client.post(
            f'/api/agents/{agent_id}/turns/',
            data={'prompt': 'hi'},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 200, r.content)
        bearer = {'HTTP_AUTHORIZATION': f'Bearer {box.bearer}'}
        claim = self.client.get('/api/devtools/host/next-work/?kinds=agents&protocol=2', **bearer)
        self.assertEqual(claim.status_code, 200, claim.content)
        work_id = claim.json()['work_id']
        self.assertEqual(HostWork.objects.get(pk=work_id).state, HostWork.State.RUNNING)
        r = self.client.post(
            f'/api/devtools/host/work/{work_id}/result/',
            data={'ok': True, 'detail': {'status': 'done', 'final': 'ok', 'usage': {}}},
            content_type='application/json',
            **bearer,
        )
        self.assertEqual(r.status_code, 200, r.content)
