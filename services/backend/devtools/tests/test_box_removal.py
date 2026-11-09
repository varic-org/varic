"""A dead old box never holds a project hostage: its cleanup is a note, a later move gets its
own cleanup, and a member can remove it.

Real box e2e #2 (2026-09-27): the purge for an uninstalled box sat queued forever, the next
move's purge landed on it (one active unit per project and kind) so code stayed on the
second box silently, Settings spun on "Cleaning up the old box", and the queued reason said
"No box is connected" while the new box was online.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_box_removal
"""

from datetime import timedelta

from django.contrib.auth.models import User
from django.utils import timezone

from devtools import host_work as hw
from devtools.factories import mint_host
from devtools.models import HostWork, WorkerHost, Workspace

from .test_move_box import MoveBoxTestCase

LONG_AGO = timedelta(days=2)


class DeadOldBoxTestCase(MoveBoxTestCase):
    def setUp(self):
        super().setUp()
        Workspace.objects.filter(pk=self.project.workspace_id).update(default_box=self.old)
        now = timezone.now()
        WorkerHost.objects.filter(pk=self.new.pk).update(last_seen_at=now)

    def _kill_old(self):
        WorkerHost.objects.filter(pk=self.old.pk).update(
            last_seen_at=timezone.now() - LONG_AGO, observed_at=timezone.now() - LONG_AGO
        )

    def _remove(self, box, user=None):
        self.client.force_login(user or self.user)
        return self.client.delete(
            f'/api/devtools/workspaces/{self.project.workspace_id}/boxes/{box.id}/'
        )


class TestAMoveOffADeadBox(DeadOldBoxTestCase):
    def test_the_move_is_done_at_the_switch_and_the_note_names_the_offline_old_box(self):
        self._kill_old()
        self._clone_on_new()
        status = self.client.get(self._url()).json()
        self.assertEqual(status['state'], 'idle')
        cleanup = status['cleanup']
        self.assertEqual(
            (cleanup['box_name'], cleanup['state'], cleanup['online']), ('old', 'queued', False)
        )
        self.assertEqual(
            cleanup['note'], 'old is offline — its copy is removed when it reconnects.'
        )

        hw.reclaim()
        purge = HostWork.objects.get(kind='purge')
        self.assertEqual(purge.reason, hw.box_offline('purge', 'old'))
        self.assertNotEqual(purge.reason, hw.NO_HOST)

    def test_a_second_move_after_a_dead_box_purge_gets_its_own_purge(self):
        self._kill_old()
        self._clone_on_new()
        third, third.bearer = mint_host(
            self.project.workspace, name='third', disk_free_gb=60, observed_at=timezone.now()
        )
        self.assertEqual(self._move(third.id).status_code, 200)
        clone = self._claim(third, 'clone').json()
        self._result(third, clone['work_id'], {'ok': True, 'detail': {'head': 'b' * 40}})

        purges = {w.pinned_to_id: w.state for w in HostWork.objects.filter(kind='purge')}
        self.assertEqual(purges, {self.old.id: 'queued', self.new.id: 'queued'})
        # The second box really is told to remove its copy.
        claimed = self._claim(self.new, 'purge').json()
        self.assertEqual(claimed['kind'], 'purge')
        self._result(self.new, claimed['work_id'], {'ok': True})
        self.assertEqual(HostWork.objects.get(kind='purge', pinned_to=self.new).state, 'done')

    def test_a_purge_pinned_to_a_switched_off_box_ends_by_name(self):
        self._clone_on_new()
        WorkerHost.objects.filter(pk=self.old.pk).update(enabled=False)
        hw.reclaim()
        purge = HostWork.objects.get(kind='purge')
        self.assertEqual((purge.state, purge.error_kind), ('failed', 'box_removed'))
        self.assertIn('old', purge.reason)


class TestRemoveABox(DeadOldBoxTestCase):
    def test_removing_a_dead_box_fails_its_units_and_moves_the_default_to_a_live_box(self):
        self._kill_old()
        self._clone_on_new()
        res = self._remove(self.old)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual([(b['name'], b['is_default']) for b in res.json()], [('new', True)])

        purge = HostWork.objects.get(kind='purge')
        self.assertEqual((purge.state, purge.error_kind), ('failed', 'box_removed'))
        self.assertEqual(purge.reason, hw.box_gone('purge', 'old'))
        self.assertEqual(Workspace.objects.get(pk=self.project.workspace_id).default_box, self.new)
        self.assertFalse(WorkerHost.objects.filter(pk=self.old.pk).exists())
        # Its token died with it.
        self.assertEqual(self._claim(self.old, 'purge').status_code, 401)
        cleanup = self.client.get(self._url()).json()['cleanup']
        self.assertEqual((cleanup['state'], cleanup['note']), ('failed', purge.reason))

    def test_a_box_a_project_still_lives_on_is_refused_with_the_projects(self):
        res = self._remove(self.old)
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()['projects'], [{'id': self.project.id, 'name': 'acme'}])
        # By id too: two projects on one box can share a name.
        self.assertIn(f'acme (#{self.project.id})', res.json()['detail'])
        self.assertTrue(WorkerHost.objects.filter(pk=self.old.pk).exists())

    def test_only_a_member_of_that_workspace_can_remove_a_box(self):
        stranger = User.objects.create(username='stranger')
        self.assertEqual(self._remove(self.new, user=stranger).status_code, 403)
        self.assertTrue(WorkerHost.objects.filter(pk=self.new.pk).exists())
