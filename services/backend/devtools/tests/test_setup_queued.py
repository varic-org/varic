"""An early Setup press QUEUES; it never refuses (R425).

A person presses Setup before their box has connected. That used to be a 400 naming the missing
box, so the press was lost and had to be made again later. Now it queues one unit of box work,
answers 202 with no stream behind it, and the box picks it up whenever it connects.

The press must NOT take the project's run slot: that slot carries a 25-minute lease, and a
queued press would be swept to "passed twenty minutes" while the box it is waiting for has not
even connected. The slot is taken when a box claims the work.

Run: infra/scripts/backend_tests.sh devtools.tests.test_setup_queued
"""

from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone

from .. import host_work, setup_store
from ..factories import attach_box, builtin_harness, give_anthropic
from ..models import HostWork, Project, Workspace, WorkspaceMembership
from .test_setup_cloud import _cage_on, _github_ok


class EarlySetupPressTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('owner', 'owner@example.com', 'pw')
        self.workspace = Workspace.objects.create(name='w', slug='w', created_by=self.user)
        WorkspaceMembership.objects.create(
            workspace=self.workspace, user=self.user, status=WorkspaceMembership.Status.ACTIVE
        )
        self.project = Project.objects.create(
            # Its branch confirmed: setup's first question is `test_setup_branch`'s.
            branch_from='user',
            branch_confirmed_at=timezone.now(),
            harness=builtin_harness('claude'),
            name='acme',
            owner=self.user,
            workspace=self.workspace,
            github_repo='acme/acme',
        )
        give_anthropic(self.project)
        # NO BOX. Nothing has connected yet -- the state every new cloud project starts in.
        self.client = Client()
        self.client.force_login(self.user)

    def _press(self):
        with _cage_on(), _github_ok():
            return self.client.post(
                f'/api/devtools/setup/capture/?project_id={self.project.id}',
                data={},
                content_type='application/json',
            )

    def _status(self):
        with _cage_on():
            return self.client.get(
                f'/api/devtools/setup/status/?project_id={self.project.id}'
            ).json()

    def test_a_press_with_no_box_queues_instead_of_refusing(self):
        res = self._press()
        self.assertEqual(res.status_code, 202)
        self.assertNotEqual(res['content-type'], 'text/event-stream')
        body = res.json()
        self.assertEqual(body['state'], 'queued')
        self.assertEqual(body['reason'], host_work.NO_HOST)
        work = HostWork.objects.get(pk=body['work_id'])
        self.assertEqual(
            (work.project_id, work.kind, work.state), (self.project.id, 'setup', 'queued')
        )

    def test_a_second_press_returns_the_same_queued_work(self):
        first = self._press().json()
        second = self._press()
        self.assertEqual(second.status_code, 202)
        self.assertEqual(second.json()['work_id'], first['work_id'])
        self.assertEqual(HostWork.objects.filter(project=self.project).count(), 1)

    def test_status_says_queued_and_why_and_is_not_running(self):
        self._press()
        out = self._status()
        self.assertTrue(out['queued'])
        self.assertEqual(out['queued_reason'], host_work.NO_HOST)
        self.assertFalse(out['running'])
        self.assertNotIn('last_attempt', out)

    def test_nothing_queued_says_nothing(self):
        out = self._status()
        self.assertNotIn('queued', out)
        self.assertNotIn('queued_reason', out)

    def test_a_queued_press_outlives_the_run_lease(self):
        """The bug a press-time claim would cause: swept to TIMED_OUT while still waiting."""
        self._press()
        later = timezone.now() + timedelta(seconds=setup_store.RUN_LEASE_S + 60)
        with mock.patch('django.utils.timezone.now', return_value=later):
            host_work.reclaim(now=later)
            out = self._status()
        self.assertTrue(out['queued'])
        self.assertFalse(out['running'])
        self.assertNotIn('last_attempt', out)
        self.assertEqual(HostWork.objects.get(project=self.project).state, 'queued')

    def test_a_box_connecting_picks_it_up_and_status_flips_to_running(self):
        work_id = self._press().json()['work_id']
        box = attach_box(self.project, name='box-1')
        res = self.client.get(
            '/api/devtools/host/next-work/?kinds=setup', HTTP_AUTHORIZATION=f'Bearer {box.bearer}'
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['work_id'], work_id)
        out = self._status()
        self.assertTrue(out['running'])
        self.assertEqual(out['running_origin'], 'manual')
        self.assertNotIn('queued', out)

    def test_a_press_with_a_live_box_still_streams(self):
        """The live path is unchanged, and the box's claim does not trip over its slot."""
        box = attach_box(self.project, name='box-1', last_seen_at=timezone.now())
        res = self._press()
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res['content-type'], 'text/event-stream')
        claimed = host_work.claim(box, ['setup'])
        self.assertIsNotNone(claimed)
        self.assertTrue(self._status()['running'])
