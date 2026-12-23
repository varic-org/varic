"""A `pending` rulebook must say why nothing is happening, and offer the way out.

A pending scan is claimed by the project's worker, so the page tells apart: no worker has
ever connected, the worker has gone away, the worker is connected and takes no scans, and
genuinely queued behind a live worker. Generate again is offered only where it changes
something: a pending rulebook with no unit on the queue.

Run: SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_rulebook_wedge
"""

from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from .. import rulebook_scan
from ..factories import attach_box, give_anthropic, give_github, mkproject
from ..models import HostWork, ProjectRulebook, WorkerHost, Workspace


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

    def _worker(self, seen=timedelta(0), kinds=('setup', 'rulebook_scan')):
        host = attach_box(self.project, work_kinds=list(kinds))
        WorkerHost.objects.filter(pk=host.pk).update(last_seen_at=timezone.now() - seen)
        return host

    def test_pending_with_no_worker_is_named_not_spun(self):
        body = self._get()
        self.assertTrue(body['pending_stale'])
        status = body['scan_status'].lower()
        self.assertIn('nothing has connected', status)
        self.assertNotIn('queued', status)
        self.assertNotIn('generating', status)

    def test_pending_behind_a_live_worker_says_queued(self):
        self._worker()
        rulebook_scan.queue(self.project)
        body = self._get()
        self.assertEqual(body['scan_status'], 'Queued')
        self.assertFalse(body['pending_stale'])

    def test_pending_behind_a_worker_that_went_away_is_not_queued(self):
        self._worker(seen=timedelta(days=3))
        status = self._get()['scan_status'].lower()
        self.assertNotIn('queued', status)
        self.assertIn('not checked in', status)

    def test_a_box_workspace_waits_for_its_worker_in_worker_words(self):
        Workspace.objects.filter(pk=self.project.workspace_id).update(runs_on='box')
        self.project.refresh_from_db()
        self.assertEqual(self._get()['scan_status'], 'Queued. Starts when your worker is back.')
        self._worker(seen=timedelta(hours=2))
        self.assertEqual(self._get()['scan_status'], 'Your worker has not checked in recently')

    def test_a_connected_worker_that_takes_no_scans_says_so(self):
        self._worker(kinds=('setup',))
        rulebook_scan.queue(self.project)
        body = self._get()
        self.assertEqual(
            body['scan_status'], 'Your worker is connected but isn’t ready to run scans yet'
        )
        # Its unit is on the queue: Generate again would land in the same wait.
        self.assertFalse(body['pending_stale'])
        self.assertEqual(self._rescan().status_code, 409)

    def test_a_scan_waiting_on_a_sign_in_that_cannot_run_on_a_worker_says_which(self):
        self._worker()
        unit = rulebook_scan.queue(self.project)
        HostWork.objects.filter(pk=unit.pk).update(
            error_kind='no_credential', reason='A Claude sign-in runs on this computer only.'
        )
        self.assertEqual(self._get()['scan_status'], 'A Claude sign-in runs on this computer only.')

    def test_rescan_is_offered_on_a_pending_with_nothing_queued(self):
        resp = self._rescan()
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertTrue(rulebook_scan.active(self.project))
        self.assertFalse(self._get()['pending_stale'])

    def test_rescan_refuses_a_scan_that_is_genuinely_queued(self):
        self._worker()
        rulebook_scan.queue(self.project)
        self.assertEqual(self._rescan().status_code, 409)

    def test_scan_error_is_returned(self):
        self.rb.scan_state = 'failed'
        self.rb.scan_error = 'clone failed: repository not found'
        self.rb.save(update_fields=['scan_state', 'scan_error'])
        body = self._get()
        self.assertEqual(body['scan_error'], 'clone failed: repository not found')
        self.assertIn('clone failed', body['scan_status'])
