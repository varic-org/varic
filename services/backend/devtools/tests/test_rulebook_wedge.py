"""A `pending` rulebook must say why nothing is happening, and offer the way out.

WHY THIS FILE EXISTS. Projects 45 and 47 on prod sit at `scan_state='pending'` with an empty
`scan_error` and NO `devtools_runnertoken` row. `/runner/next-scan/` is `RunnerTokenAuth`, so
with no token nothing can even authenticate to claim the scan; `reclaim_stale_scans` only
sweeps `scanning` rows with an expired lease, so no sweeper rescues a `pending` one. The label
helper that could have named this (`api/core_rulebook._rulebook_scan_status_label`) had zero
call sites, and `RulebookOut` carried neither a status nor `scan_error` — which the frontend
has always rendered. The result on screen was a permanent "Rescanning…" spinner above a
disabled button, telling the user to press the thing it had disabled.

So this pins the three states apart: never seen, seen but not recently, and genuinely queued
behind a live runner — and pins that the escape hatch (rescan) is open on the first two.

Run: infra/scripts/backend_tests.sh devtools.tests.test_rulebook_wedge
"""

from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone

from .. import box_rpc
from ..factories import attach_box, give_anthropic, give_github, mkproject
from ..models import ProjectRulebook, RunnerToken, WorkerHost, Workspace
from . import test_box_rpc as rpc


class TestRulebookWedge(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('wedge_u', 'wedge@t.com', 'pw')
        self.client.force_login(self.user)
        self.project = mkproject(
            name='P', github_repo='o/r', owner=self.user, rulebook_enabled=True
        )
        give_github(self.project, 'ghp_test', validated=True)
        give_anthropic(self.project, 'sk-ant-test', validated=True)
        self.rb = ProjectRulebook.objects.create(project=self.project, scan_state='pending')

    def _get(self):
        resp = self.client.get(f'/api/devtools/projects/{self.project.id}/rulebook/')
        self.assertEqual(resp.status_code, 200)
        return resp.json()

    def _rescan(self):
        return self.client.post(f'/api/devtools/projects/{self.project.id}/rulebook/rescan/')

    def test_pending_with_no_runner_is_named_not_spun(self):
        """45/47's exact state: no RunnerToken row at all. 'Never seen' is not 'seen long ago'
        and is certainly not 'Queued' — nothing exists that could pick this scan up."""
        self.assertFalse(RunnerToken.objects.filter(project=self.project).exists())
        body = self._get()
        self.assertTrue(body['pending_stale'])
        status = body['scan_status'].lower()
        self.assertIn('nothing has connected', status)
        self.assertNotIn('runner', status)
        self.assertNotIn('queued', status)
        self.assertNotIn('generating', status)

    def test_pending_with_a_live_runner_says_queued(self):
        RunnerToken.objects.create(project=self.project, last_seen_at=timezone.now())
        body = self._get()
        self.assertEqual(body['scan_status'], 'Queued')
        self.assertFalse(body['pending_stale'])

    def test_pending_with_a_stale_runner_is_not_queued(self):
        RunnerToken.objects.create(
            project=self.project, last_seen_at=timezone.now() - timedelta(days=3)
        )
        body = self._get()
        self.assertTrue(body['pending_stale'])
        status = body['scan_status'].lower()
        self.assertNotIn('queued', status)
        self.assertIn('not checked in', status)

    def _on_box(self):
        Workspace.objects.filter(pk=self.project.workspace_id).update(runs_on='box')
        self.project.refresh_from_db()

    @override_settings(VARIC_BOX_EXECUTION=True)
    def test_a_box_project_waits_for_its_box_in_box_words(self):
        self._on_box()
        status = self._get()['scan_status']
        self.assertEqual(status, 'Queued. Starts when your worker is back.')
        host = attach_box(self.project)
        WorkerHost.objects.filter(pk=host.pk).update(
            last_seen_at=timezone.now() - timedelta(hours=2)
        )
        body = self._get()
        self.assertEqual(body['scan_status'], 'Your worker has not checked in recently')
        self.assertTrue(body['pending_stale'])

    def _online_box(self):
        box_rpc._client = rpc.FakeRedis()
        self.addCleanup(setattr, box_rpc, '_client', None)
        host = attach_box(self.project)
        WorkerHost.objects.filter(pk=host.pk).update(last_seen_at=timezone.now())
        box_rpc._client.set(box_rpc.LIVE.format(host.id), 'conn', ex=45)

    def test_a_connected_box_that_runs_no_scans_says_so_and_offers_no_dead_end(self):
        """Prod, 2026-10-10: the project's box was online and the page said "Nothing has
        connected", then offered Generate again -- which queued the scan into the same wait."""
        self._online_box()
        waiting = 'Your worker is connected but isn’t ready to run scans yet'
        cases = {'workspace not on its box': (True, 'fleet'), 'boxes run nothing': (False, 'box')}
        for name, (flag, runs_on) in cases.items():
            Workspace.objects.filter(pk=self.project.workspace_id).update(runs_on=runs_on)
            with self.subTest(name), override_settings(VARIC_BOX_EXECUTION=flag):
                body = self._get()
                self.assertEqual(body['scan_status'], waiting)
                self.assertFalse(body['pending_stale'])
                self.assertEqual(self._rescan().status_code, 409)

    def test_a_box_that_went_away_and_runs_no_scans_is_the_same_wait(self):
        """Its return starts nothing, so "has not checked in" plus Generate again is the same
        dead end one restart later."""
        host = attach_box(self.project)
        WorkerHost.objects.filter(pk=host.pk).update(
            last_seen_at=timezone.now() - timedelta(hours=2)
        )
        body = self._get()
        self.assertIn('isn’t ready to run scans yet', body['scan_status'])
        self.assertFalse(body['pending_stale'])

    def test_a_runner_holding_the_token_still_says_queued_beside_such_a_box(self):
        """`next_scan` has no box gate: a runner started by hand claims this scan."""
        self._online_box()
        RunnerToken.objects.create(project=self.project, last_seen_at=timezone.now())
        body = self._get()
        self.assertEqual(body['scan_status'], 'Queued')
        self.assertFalse(body['pending_stale'])

    @override_settings(VARIC_BOX_EXECUTION=True)
    def test_a_connected_box_that_runs_scans_says_queued(self):
        self._online_box()
        self._on_box()
        body = self._get()
        self.assertEqual(body['scan_status'], 'Queued')
        self.assertFalse(body['pending_stale'])

    def test_a_local_project_is_never_queued_however_live_its_runner_is(self):
        """`next_scan` refuses a LOCAL project outright, so a live token means nothing here."""
        self.project.execution_mode = self.project.ExecutionMode.LOCAL
        self.project.save(update_fields=['execution_mode'])
        RunnerToken.objects.create(project=self.project, last_seen_at=timezone.now())
        body = self._get()
        self.assertTrue(body['pending_stale'])
        self.assertNotIn('queued', body['scan_status'].lower())
        self.assertIn('your own machine', body['scan_status'])

    def test_rescan_is_offered_on_an_unreachable_pending(self):
        """The wedge's only escape. A pending row nothing can claim used to 409 ('not ready to
        regenerate yet'), which left the user with no action at all."""
        resp = self._rescan()
        self.assertEqual(resp.status_code, 200, resp.content)

    def test_rescan_still_refuses_a_scan_that_is_genuinely_in_flight(self):
        RunnerToken.objects.create(project=self.project, last_seen_at=timezone.now())
        resp = self._rescan()
        self.assertEqual(resp.status_code, 409)

    def test_scan_error_is_returned_by_the_cloud_plane(self):
        """The frontend has rendered `scan_error` since the tab was written; cloud never sent
        it, so a failed scan's reason died in the database."""
        self.rb.scan_state = 'failed'
        self.rb.scan_error = 'clone failed: repository not found'
        self.rb.save(update_fields=['scan_state', 'scan_error'])
        body = self._get()
        self.assertEqual(body['scan_error'], 'clone failed: repository not found')
        self.assertIn('clone failed', body['scan_status'])
