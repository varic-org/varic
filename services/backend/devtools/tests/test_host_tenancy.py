"""A box is ONE workspace's machine. Another tenant's work is invisible to it.

Two workspaces, one box each. Before migration 0127 any enabled box could claim any
project's queued unit, read its key and write its result -- on a multi-tenant deployment
that is one customer's machine cloning another customer's repo. Each test below is one door
that must stay shut.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_host_tenancy
"""

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone

from .. import host_work as hw
from ..factories import attach_box, give_anthropic, mkproject
from ..models import HostWork
from .test_setup_cloud import _cage_on, _github_ok


class TwoTenantsTestCase(TestCase):
    def setUp(self):
        self.alice = User.objects.create_user('alice', 'a@example.com', 'pw')
        self.bob = User.objects.create_user('bob', 'b@example.com', 'pw')
        self.project_a = mkproject(owner=self.alice, name='a', github_repo='a/a')
        self.project_b = mkproject(owner=self.bob, name='b', github_repo='b/b')
        self.assertNotEqual(self.project_a.workspace_id, self.project_b.workspace_id)
        for project in (self.project_a, self.project_b):
            give_anthropic(project)
        seen = {'last_seen_at': timezone.now(), 'disk_free_gb': 60}
        # The SAME name in both: names are unique per workspace, not per deployment.
        self.box_a = attach_box(self.project_a, name='box', **seen)
        self.box_b = attach_box(self.project_b, name='box', **seen)

    def _get(self, path, box):
        return self.client.get(path, HTTP_AUTHORIZATION=f'Bearer {box.bearer}')

    def _post(self, path, body, box):
        return self.client.post(
            path,
            data=body,
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {box.bearer}',
        )

    def _claim(self, box):
        return self._get('/api/devtools/host/next-work/?kinds=setup', box)


class TestClaim(TwoTenantsTestCase):
    def test_another_workspaces_queued_unit_is_not_served(self):
        hw.enqueue(self.project_b)
        self.assertEqual(self._claim(self.box_a).status_code, 204)
        self.assertEqual(self._claim(self.box_b).status_code, 200)


class TestHeldUnit(TwoTenantsTestCase):
    def setUp(self):
        super().setUp()
        hw.enqueue(self.project_b)
        self.work_id = self._claim(self.box_b).json()['work_id']
        self.base = f'/api/devtools/host/work/{self.work_id}'

    def test_box_a_cannot_read_bs_credential(self):
        self.assertEqual(self._get(f'{self.base}/credential/', self.box_a).status_code, 409)

    def test_box_a_cannot_post_progress_on_bs_unit(self):
        got = self._post(f'{self.base}/progress/', {'seq': 1, 'frames': []}, self.box_a)
        self.assertEqual(got.status_code, 409)

    def test_box_a_cannot_post_bs_result(self):
        got = self._post(f'{self.base}/result/', {'ok': False, 'error': 'x'}, self.box_a)
        self.assertEqual(got.status_code, 409)
        self.assertEqual(HostWork.objects.get(pk=self.work_id).state, HostWork.State.RUNNING)


class TestAssignments(TwoTenantsTestCase):
    def test_box_a_is_told_only_about_its_own_projects(self):
        got = self._get('/api/devtools/host/assignments/', self.box_a)
        self.assertEqual(got.status_code, 200)
        ids = [p['project_id'] for p in got.json()['projects']]
        self.assertEqual(ids, [self.project_a.id])


class TestLiveness(TwoTenantsTestCase):
    def test_a_live_box_elsewhere_does_not_make_this_project_live(self):
        self.box_b.last_seen_at = None
        self.box_b.save(update_fields=['last_seen_at'])
        client = Client()
        client.force_login(self.bob)
        with _cage_on(), _github_ok():
            res = client.post(
                f'/api/devtools/setup/capture/?project_id={self.project_b.id}',
                data={},
                content_type='application/json',
            )
        self.assertEqual(res.status_code, 202, 'box A made B look live')

        work = HostWork.objects.get(pk=res.json()['work_id'])
        HostWork.objects.filter(pk=work.pk).update(error_kind='', reason='')
        hw.reclaim()
        work.refresh_from_db()
        self.assertEqual((work.state, work.error_kind), (HostWork.State.QUEUED, 'no_host'))
