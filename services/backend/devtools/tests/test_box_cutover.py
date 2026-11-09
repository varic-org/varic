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
from datetime import timedelta

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from devtools import box_cutover
from devtools.factories import attach_box, give_anthropic, give_github, mkproject
from devtools.models import (
    DevToolsTicket,
    HostWork,
    Run,
    RunJob,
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
        self.project = _fleet_project(self.user, 'acme', execution_mode='cloud')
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
        old = _fleet_project(self.user, 'legacy', execution_mode='cloud')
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
    def test_a_local_project_keeps_its_token(self):
        local = mkproject(
            owner=self.user,
            name='laptop',
            github_repo='o/laptop',
            execution_mode='local',
            workspace=self.project.workspace,
        )
        token = RunnerToken.objects.create(project=local).token

        self._check_in()

        self.assertEqual(self._token(local), token)

    def test_an_unrelated_workspace_is_untouched(self):
        other = User.objects.create(username='otherteam')
        theirs = _fleet_project(other, 'otherteam', execution_mode='cloud')
        token = self._token(theirs)

        self._check_in()

        self.assertNotEqual(theirs.workspace_id, self.project.workspace_id)
        self.assertEqual(self._runs_on(theirs), 'fleet')
        self.assertEqual(self._token(theirs), token)
        claim = self.client.get(CLAIM, HTTP_AUTHORIZATION=f'Bearer {token}')
        self.assertEqual(claim.status_code, 204)


class TestRunnerStatusFromTheBox(CutoverTestCase):
    def _status(self):
        self.client.force_login(self.user)
        resp = self.client.get(f'/api/devtools/projects/{self.project.id}/runner/')
        self.assertEqual(resp.status_code, 200, resp.content)
        return resp.json()

    def test_an_online_box_reports_itself(self):
        self._check_in()
        body = self._status()
        self.assertEqual(
            (body['host'], body['up'], body['status_label']), ('box-a', True, 'Online')
        )
        self.assertEqual(body['activity'], 'Idle')
        self.assertEqual(body['desired'], 'absent')
        self.assertIsNotNone(body['last_status_at'])

    def test_a_running_ticket_on_the_box_is_the_activity(self):
        self._check_in()
        HostWork.objects.create(
            project=self.project,
            workspace_id=self.project.workspace_id,
            kind='tickets',
            state='running',
            host=self.host,
            claimed_at=timezone.now(),
        )
        ticket = DevToolsTicket.objects.create(
            id='CUT-1', type='fix', what_to_do='x', owner=self.user, project=self.project
        )
        run = Run.objects.create(owner=self.user, project=self.project)
        RunJob.objects.create(
            run=run,
            ticket=ticket,
            owner=self.user,
            project=self.project,
            status=RunJob.Status.RUNNING,
            claimed_at=timezone.now(),
        )
        body = self._status()
        self.assertEqual(body['activity'], 'Running ticket CUT-1')
        self.assertTrue(body['serving'])

    def test_the_project_says_where_it_runs(self):
        # Settings keeps the machine token off a box project: the box connects itself.
        self.client.force_login(self.user)
        url = f'/api/devtools/projects/{self.project.id}/'
        self.assertEqual(self.client.get(url).json()['runs_on'], 'fleet')
        self._check_in()
        self.assertEqual(self.client.get(url).json()['runs_on'], 'box')

    def test_a_finished_ticket_is_not_the_activity_while_the_session_idles(self):
        # Real box e2e: a killed runner's job sat RUNNING on its lease after the requeued
        # run finished the ticket, and Your box said "Running ticket S2-001" beside "Done".
        self._check_in()
        HostWork.objects.create(
            project=self.project,
            workspace_id=self.project.workspace_id,
            kind='tickets',
            state='running',
            host=self.host,
            claimed_at=timezone.now(),
        )
        ticket = DevToolsTicket.objects.create(
            id='CUT-2',
            type='fix',
            what_to_do='x',
            owner=self.user,
            project=self.project,
            status='done',
        )
        run = Run.objects.create(owner=self.user, project=self.project)
        RunJob.objects.create(
            run=run,
            ticket=ticket,
            owner=self.user,
            project=self.project,
            status=RunJob.Status.RUNNING,
            claimed_at=timezone.now(),
        )
        self.assertEqual(self._status()['activity'], 'Idle')

    def test_last_heartbeat_is_the_freshest_stamp(self):
        self._check_in()
        fresh = timezone.now()
        self.host.__class__.objects.filter(pk=self.host.pk).update(
            last_seen_at=fresh, observed_at=fresh - timedelta(minutes=4)
        )
        self.assertEqual(self._status()['last_status_at'], fresh.isoformat())

    def test_a_silent_box_reads_offline(self):
        self._check_in()
        self.host.__class__.objects.filter(pk=self.host.pk).update(
            last_seen_at=timezone.now() - timedelta(hours=2)
        )
        body = self._status()
        self.assertEqual((body['up'], body['status_label']), (False, 'Offline'))

    def test_the_shape_is_unchanged(self):
        self.client.force_login(self.user)
        fleet = set(self.client.get(f'/api/devtools/projects/{self.project.id}/runner/').json())
        self._check_in()
        self.assertEqual(set(self._status()), fleet)


class TestNoOpControls(CutoverTestCase):
    """Installed desktops still POST these four; each answers the status shape, changes nothing,
    and says why in `status_label`."""

    def test_each_old_control_is_a_shape_stable_no_op(self):
        self._check_in()
        self.client.force_login(self.user)
        base = f'/api/devtools/projects/{self.project.id}/runner/'
        shape = set(self.client.get(base).json())
        for verb in ('retry', 'stop', 'start', 'restart'):
            resp = self.client.post(f'{base}{verb}/')
            self.assertEqual(resp.status_code, 200, (verb, resp.content))
            body = resp.json()
            self.assertEqual(set(body), shape, verb)
            self.assertIn('nothing to retry, stop, start or restart', body['status_label'])
            self.assertEqual((body['host'], body['up']), ('box-a', True), verb)
        self.assertEqual(self._runs_on(), 'box')

    def test_a_stranger_gets_404(self):
        stranger = User.objects.create(username='stranger')
        self.client.force_login(stranger)
        resp = self.client.post(f'/api/devtools/projects/{self.project.id}/runner/stop/')
        self.assertEqual(resp.status_code, 404)

    def test_a_local_project_says_so(self):
        local = mkproject(
            owner=self.user,
            name='laptop',
            github_repo='o/laptop',
            execution_mode='local',
            workspace=self.project.workspace,
        )
        self.client.force_login(self.user)
        body = self.client.get(f'/api/devtools/projects/{local.id}/runner/').json()
        self.assertEqual((body['up'], body['desired']), (False, 'absent'))
        self.assertIn('Local execution', body['status_label'])


@override_settings(VARIC_BOX_EXECUTION=True)
class TestConcurrentCheckIns(TransactionTestCase):
    def test_exactly_one_of_two_concurrent_cutovers_wins(self):
        user = User.objects.create(username='race')
        project = _fleet_project(user, 'race', execution_mode='cloud')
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
