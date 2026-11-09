"""The sweeper: a box that goes away produces a NAMED failure, never a spinner.

Two clauses, and the second one is scar tissue rather than symmetry.

`reclaim_stale_scans` filters `scan_state='scanning'` AND an expired lease, so a `pending`
row — NULL lease, never claimed — can never match it. That is exactly how projects 45 and 47
sat at `pending` with an empty error for two days while the UI said "Rescanning…" and
disabled the button telling the user to press it. A queued unit with no live box is the same
shape, so it gets a NAME here or we ship the same bug with a new spelling.

The distinction between the two clauses is deliberate:

  * an expired RUNNING lease is `failed: host_lost` — the box died, the workspace is gone,
    and resuming would need the workspace to survive the box;
  * a QUEUED unit with no live box STAYS QUEUED and is merely named. A box coming online
    tomorrow should still pick it up; flipping it to failed would throw away work nobody
    has decided to abandon.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_host_sweeper
"""

import os
from datetime import timedelta

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from devtools import host_work as hw
from devtools import setup_store
from devtools.factories import attach_box, mkproject
from devtools.models import HostWork, ProjectSetupRecipe, WorkerHost


class TestSweeper(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='dev')
        self.project = mkproject(
            owner=self.user, name='acme', github_repo='o/acme', execution_mode='cloud'
        )
        self.host = attach_box(self.project, name='hetzner-1', last_seen_at=timezone.now())

    def _running(self, *, lease_minutes):
        work = hw.enqueue(self.project)
        setup_store.claim(self.project, origin='manual')
        HostWork.objects.filter(pk=work.pk).update(
            state=HostWork.State.RUNNING,
            host=self.host,
            claimed_at=timezone.now(),
            lease_expires_at=timezone.now() + timedelta(minutes=lease_minutes),
        )
        return HostWork.objects.get(pk=work.pk)

    def test_expired_lease_becomes_failed_host_lost(self):
        work = self._running(lease_minutes=-1)

        from devtools.tasks import reclaim_stale_work

        reclaim_stale_work()

        work.refresh_from_db()
        self.assertEqual(work.state, HostWork.State.FAILED)
        self.assertEqual(work.error_kind, 'host_lost')
        self.assertIsNone(work.lease_expires_at)
        self.assertTrue(work.reason, 'a failure with nothing to say is a spinner with a label')

        # And the PROJECT row, which is what the page reads. A unit that failed while the
        # project still says `running` is the spinner-forever bug wearing a new hat.
        recipe = ProjectSetupRecipe.objects.get(project=self.project)
        self.assertEqual(recipe.run_state, ProjectSetupRecipe.RunState.FAILED)
        self.assertEqual(recipe.run_reason, work.reason)

    def test_a_live_lease_is_left_alone(self):
        work = self._running(lease_minutes=10)

        from devtools.tasks import reclaim_stale_work

        reclaim_stale_work()

        work.refresh_from_db()
        self.assertEqual(work.state, HostWork.State.RUNNING)

    def test_queued_with_no_live_host_is_named_not_spun(self):
        WorkerHost.objects.filter(pk=self.host.pk).update(
            last_seen_at=timezone.now() - timedelta(hours=3)
        )
        work = hw.enqueue(self.project)

        from devtools.tasks import reclaim_stale_work

        reclaim_stale_work()

        work.refresh_from_db()
        # STAYS QUEUED. A box coming online tomorrow should still pick this up.
        self.assertEqual(work.state, HostWork.State.QUEUED)
        self.assertEqual(work.error_kind, 'no_host')
        self.assertIn('no worker is connected', work.reason.lower())

    def test_a_named_queued_unit_is_cleared_when_a_box_comes_back(self):
        work = hw.enqueue(self.project)
        HostWork.objects.filter(pk=work.pk).update(error_kind='no_host', reason='…')

        from devtools.tasks import reclaim_stale_work

        reclaim_stale_work()

        work.refresh_from_db()
        self.assertEqual(work.error_kind, '', 'the box is live and the row still says no_host')

    def test_a_box_that_has_never_checked_in_is_not_live(self):
        """`last_seen_at IS NULL` is "never connected", which is projects 45/47's exact
        state — and the branch the original wedge was missing."""
        WorkerHost.objects.filter(pk=self.host.pk).update(last_seen_at=None)
        work = hw.enqueue(self.project)

        from devtools.tasks import reclaim_stale_work

        reclaim_stale_work()

        work.refresh_from_db()
        self.assertEqual(work.error_kind, 'no_host')

    def test_liveness_outlives_the_five_minute_coarsening(self):
        """`WorkerHostAuth` only writes `last_seen_at` when it is already 5 minutes stale, so
        a window under ten minutes would call a perfectly healthy box dead on every other
        tick. The constant has to be read against the coarsening, not against the poll."""
        from devtools.api import host as api_host

        self.assertGreater(hw.HOST_LIVE_S, 3 * api_host.POLL_INTERVAL_S)
        self.assertGreater(hw.HOST_LIVE_S, 120 * 5, 'shorter than twice the coarsening window')

    def test_an_excluded_project_does_not_count_a_box_as_live(self):
        from devtools.models import WorkerHostProject

        WorkerHostProject.objects.create(host=self.host, project=self.project, allowed=False)
        work = hw.enqueue(self.project)

        from devtools.tasks import reclaim_stale_work

        reclaim_stale_work()

        work.refresh_from_db()
        self.assertEqual(work.error_kind, 'no_host')
