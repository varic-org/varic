"""R430: a box that dies mid-scan hands the scan back to its own attempt ladder.

  * the scan unit's lease runs out -> the unit fails as `host_lost`, the rulebook goes back to
    `pending` and a second attempt is queued;
  * a unit whose lease is live is left exactly as it was.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_box_loss
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from devtools import host_work as hw
from devtools.factories import attach_box, mkproject
from devtools.models import HostWork, ProjectRulebook


class BoxLossTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='dev')
        self.project = mkproject(owner=self.user, name='acme', github_repo='o/acme')
        self.host = attach_box(
            self.project, name='box-a', work_kinds=['rulebook_scan'], last_seen_at=timezone.now()
        )

    def _unit(self, kind='rulebook_scan', *, lease_minutes=-1):
        now = timezone.now()
        return HostWork.objects.create(
            project=self.project,
            workspace_id=self.project.workspace_id,
            kind=kind,
            state=HostWork.State.RUNNING,
            host=self.host,
            claimed_at=now,
            lease_expires_at=now + timedelta(minutes=lease_minutes),
        )


class TestScanLoss(BoxLossTestCase):
    def test_a_lost_scan_unit_puts_the_scan_back_on_the_queue(self):
        rulebook = ProjectRulebook.objects.create(project=self.project, scan_state='scanning')
        lost = self._unit()
        hw.reclaim()

        rulebook.refresh_from_db()
        self.assertEqual(rulebook.scan_state, 'pending')
        lost.refresh_from_db()
        self.assertEqual((lost.state, lost.error_kind), (HostWork.State.FAILED, 'host_lost'))
        again = HostWork.objects.get(kind='rulebook_scan', state=HostWork.State.QUEUED)
        self.assertEqual((again.project_id, again.attempt), (self.project.id, 2))

    def test_a_live_lease_is_left_alone(self):
        rulebook = ProjectRulebook.objects.create(project=self.project, scan_state='scanning')
        work = self._unit(lease_minutes=5)
        hw.reclaim()

        work.refresh_from_db()
        rulebook.refresh_from_db()
        self.assertEqual(work.state, HostWork.State.RUNNING)
        self.assertEqual(rulebook.scan_state, 'scanning')
