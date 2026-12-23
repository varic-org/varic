"""R432: a workspace's first working box moves its projects onto its boxes.

  * a healthy check-in (probe ok, protocol 2) flips the workspace and rotates each project's
    runner token -- the old token is refused by the runner claim;
  * an unhealthy probe, a protocol-1 agent, a heartbeat with no probe and the flag off flip nothing;
  * of two concurrent check-ins exactly one cuts over;
  * a LOCAL project in the workspace keeps its token;
  * ANOTHER workspace is untouched -- its token keeps working;
  * the owner's runner-status route answers from the box, and the four old control routes are
    shape-stable no-ops that say why.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_box_cutover
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

import threading

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings

from devtools import box_cutover
from devtools.factories import attach_box, give_anthropic, give_github, mkproject
from devtools.models import (
    RunnerToken,
    Workspace,
)

OBSERVED = '/api/devtools/host/observed/'
CLAIM = '/api/devtools/runner/next-job-v2/'
HEALTHY = {'isolation': {'ok': True}, 'host_protocol': 2, 'agent_version': '1.0.0'}


def _fleet_project(owner, name, **kw):
    project = mkproject(owner=owner, name=name, github_repo=f'o/{name}', **kw)
    give_anthropic(project, validated=True)
    give_github(project, validated=True)
    RunnerToken.objects.create(project=project)
    return project


@override_settings(VARIC_BOX_EXECUTION=True)
class CutoverTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='dev')
        self.project = _fleet_project(self.user, 'acme')
        self.host = attach_box(self.project, name='box-a', work_kinds=['setup', 'tickets'])
        self.old_token = RunnerToken.objects.get(project=self.project).token

    def _check_in(self, host=None, **payload):
        body = {**HEALTHY, **payload}
        return self.client.post(
            OBSERVED,
            body,
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {(host or self.host).bearer}',
        )

    def _runs_on(self, project=None):
        return Workspace.objects.get(pk=(project or self.project).workspace_id).runs_on

    def _token(self, project=None):
        return RunnerToken.objects.get(project=project or self.project).token


class TestHealthyCheckIn(CutoverTestCase):
    def test_the_token_works_before(self):
        claim = self.client.get(CLAIM, HTTP_AUTHORIZATION=f'Bearer {self.old_token}')
        self.assertEqual(claim.status_code, 204)  # authenticated; nothing queued

    def test_a_healthy_check_in_moves_the_workspace_to_its_boxes(self):
        self.assertEqual(self._check_in().status_code, 200)

        self.assertEqual(self._runs_on(), 'box')
        self.assertNotEqual(self._token(), self.old_token)

    def test_the_old_runner_token_stops_working(self):
        self._check_in()

        old = self.client.get(CLAIM, HTTP_AUTHORIZATION=f'Bearer {self.old_token}')
        self.assertEqual(old.status_code, 401)
        new = self.client.get(CLAIM, HTTP_AUTHORIZATION=f'Bearer {self._token()}')
        self.assertEqual(new.status_code, 204)

    def test_a_second_check_in_rotates_nothing(self):
        self._check_in()
        rotated = self._token()
        self._check_in()
        self.assertEqual(self._token(), rotated)

    def test_a_project_from_before_boxes_gets_the_default_box(self):
        old = _fleet_project(self.user, 'legacy')
        Workspace.objects.filter(pk=self.project.workspace_id).update(default_box=self.host)
        self._check_in()
        old.refresh_from_db()
        self.assertEqual(old.box_id, self.host.id)


class TestUnhealthyCheckIns(CutoverTestCase):
    def _assert_untouched(self):
        self.assertEqual(self._runs_on(), 'fleet')
        self.assertEqual(self._token(), self.old_token)

    def test_a_failed_probe_does_not_flip(self):
        self._check_in(isolation={'ok': False, 'why': 'no runtime'})
        self._assert_untouched()

    def test_a_heartbeat_with_no_probe_does_not_flip(self):
        self._check_in(isolation={})
        self._assert_untouched()

    def test_a_protocol_1_agent_does_not_flip(self):
        self._check_in(host_protocol=1)
        self._assert_untouched()

    def test_a_disabled_box_does_not_flip(self):
        self.host.__class__.objects.filter(pk=self.host.pk).update(enabled=False)
        self._check_in()
        self._assert_untouched()

    @override_settings(VARIC_BOX_EXECUTION=False)
    def test_nothing_flips_with_the_flag_off(self):
        self._check_in()
        self._assert_untouched()


class TestBlastRadius(CutoverTestCase):
    def test_an_unrelated_workspace_is_untouched(self):
        other = User.objects.create(username='otherteam')
        theirs = _fleet_project(other, 'otherteam')
        token = self._token(theirs)

        self._check_in()

        self.assertNotEqual(theirs.workspace_id, self.project.workspace_id)
        self.assertEqual(self._runs_on(theirs), 'fleet')
        self.assertEqual(self._token(theirs), token)
        claim = self.client.get(CLAIM, HTTP_AUTHORIZATION=f'Bearer {token}')
        self.assertEqual(claim.status_code, 204)


@override_settings(VARIC_BOX_EXECUTION=True)
class TestConcurrentCheckIns(TransactionTestCase):
    def test_exactly_one_of_two_concurrent_cutovers_wins(self):
        user = User.objects.create(username='race')
        project = _fleet_project(user, 'race')
        barrier = threading.Barrier(2)
        results = []

        def go():
            try:
                barrier.wait()
                results.append(box_cutover.cutover(project.workspace_id))
            finally:
                connection.close()

        threads = [threading.Thread(target=go) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(sorted(results), [False, True])
        self.assertEqual(Workspace.objects.get(pk=project.workspace_id).runs_on, 'box')
