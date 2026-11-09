"""Moving a project to another box: queued work follows, running work finishes where it is,
and a copy that fails leaves the project exactly where it was.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_move_box
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from devtools import box_move, box_rpc
from devtools import host_work as hw
from devtools.factories import attach_box, give_anthropic, mint_host, mkproject, workspace_for
from devtools.models import HostWork, Project

from . import test_box_rpc as rpc

HEAD = 'a' * 40


class MoveBoxTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='owner')
        self.project = mkproject(
            owner=self.user, name='acme', github_repo='o/acme', execution_mode='cloud'
        )
        give_anthropic(self.project)
        self.old = attach_box(self.project, name='old', disk_free_gb=60, observed_at=timezone.now())
        # The old box has run this project's work, so a copy of its code is there: a purge is
        # owed only to a box something put a copy on (`box_move._may_hold_code`).
        HostWork.objects.create(
            project=self.project,
            workspace_id=self.project.workspace_id,
            kind='rulebook_scan',
            state='done',
            host=self.old,
        )
        self.new, self.new.bearer = mint_host(
            self.project.workspace, name='new', disk_free_gb=60, observed_at=timezone.now()
        )
        self.client.force_login(self.user)
        # No box holds a channel unless a test says so: "online" is the channel (B3).
        box_rpc._client = rpc.FakeRedis()
        self.addCleanup(setattr, box_rpc, '_client', None)

    def _url(self):
        return f'/api/devtools/projects/{self.project.id}/move-box/'

    def _move(self, box_id=None):
        return self.client.post(
            self._url(), data={'box_id': box_id or self.new.id}, content_type='application/json'
        )

    def _claim(self, host, kinds):
        return self.client.get(
            f'/api/devtools/host/next-work/?kinds={kinds}',
            HTTP_AUTHORIZATION=f'Bearer {host.bearer}',
        )

    def _result(self, host, work_id, body):
        return self.client.post(
            f'/api/devtools/host/work/{work_id}/result/',
            data=body,
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {host.bearer}',
        )

    def _box_id(self):
        return Project.objects.values_list('box_id', flat=True).get(pk=self.project.pk)

    def _clone_on_new(self, ok=True, **extra):
        self.assertEqual(self._move().status_code, 200)
        claimed = self._claim(self.new, 'setup,clone,purge')
        self.assertEqual(claimed.status_code, 200)
        self.assertEqual(claimed.json()['kind'], 'clone')
        body = {'ok': True, 'detail': {'head': HEAD}} if ok else {'ok': False, **extra}
        return self._result(self.new, claimed.json()['work_id'], body)


class TestStartAMove(MoveBoxTestCase):
    def test_a_move_copies_first_and_leaves_the_project_where_it_is(self):
        res = self._move()
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['state'], 'cloning')
        self.assertEqual(res.json()['target_box_id'], self.new.id)
        self.assertEqual(self._box_id(), self.old.id)
        clone = HostWork.objects.get(kind='clone')
        self.assertEqual(clone.pinned_to_id, self.new.id)
        self.assertEqual(clone.ref, 'main')

    def test_the_copy_runs_on_the_new_box_only(self):
        self._move()
        self.assertEqual(self._claim(self.old, 'setup,clone,purge').status_code, 204)
        self.assertEqual(self._claim(self.new, 'clone').json()['kind'], 'clone')

    def test_a_box_that_serves_only_setup_still_copies_without_a_model_key(self):
        """Moving a project is not a kind an operator opts a box into, and copying code
        spends no model key."""
        self.project = mkproject(owner=self.user, name='bare', github_repo='o/bare', box=self.old)
        self.assertEqual(self._move().status_code, 200)
        self.assertEqual(self._claim(self.new, 'setup,clone').status_code, 200)

    def test_another_workspaces_box_is_a_404(self):
        stranger = User.objects.create(username='stranger')
        theirs, _ = mint_host(workspace_for(stranger), name='theirs')
        self.assertEqual(self._move(theirs.id).status_code, 404)
        self.assertFalse(HostWork.objects.filter(kind='clone').exists())

    def test_only_the_owner_can_move_it(self):
        other = User.objects.create(username='other')
        self.client.force_login(other)
        self.assertEqual(self._move().status_code, 404)

    def test_moving_to_the_box_it_is_on_is_refused(self):
        self.assertEqual(self._move(self.old.id).status_code, 409)

    def test_a_move_a_box_is_copying_right_now_cannot_be_overtaken(self):
        self.assertEqual(self._move().status_code, 200)
        self._claim(self.new, 'clone')
        third, third.bearer = mint_host(self.project.workspace, name='third')
        again = self._move(third.id)
        self.assertEqual(again.status_code, 409)
        self.assertIn('new is copying the code right now', again.json()['detail'])


class TestAMoveToAnOfflineBox(MoveBoxTestCase):
    """Real box, 2026-09-27: a move queued on a box that was off 409'd every later move,
    Settings hid Move, and the only way out was removing the box."""

    def setUp(self):
        super().setUp()
        self.third, self.third.bearer = mint_host(self.project.workspace, name='third')
        self.assertEqual(self._move().status_code, 200)  # `new` never comes online

    def test_the_next_move_supersedes_a_copy_no_box_has_started(self):
        res = self._move(self.third.id)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(
            (res.json()['state'], res.json()['target_box_id']), ('cloning', self.third.id)
        )
        self.assertEqual(
            list(HostWork.objects.filter(kind='clone').values_list('pinned_to_id', flat=True)),
            [self.third.id],
        )

    def test_it_can_be_cancelled_and_the_project_stays_put(self):
        res = self.client.delete(self._url())
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()['state'], 'idle')
        self.assertEqual(self._box_id(), self.old.id)
        self.assertFalse(HostWork.objects.filter(kind='clone').exists())

    def test_a_copy_its_box_claimed_then_went_quiet_on_can_be_cancelled(self):
        self._claim(self.new, 'clone')  # no channel: `new` is offline from here on
        res = self.client.delete(self._url())
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()['state'], 'failed')
        self.assertEqual(res.json()['reason'], box_move.CANCELLED)
        self.assertEqual(self._box_id(), self.old.id)
        self.assertEqual(self._move(self.third.id).status_code, 200)

    def test_nothing_to_cancel_is_said_plainly_and_only_the_owner_may(self):
        self.client.delete(self._url())
        again = self.client.delete(self._url())
        self.assertEqual(
            (again.status_code, again.json()['detail']), (409, box_move.NOTHING_TO_CANCEL)
        )
        self.client.force_login(User.objects.create(username='other'))
        self.assertEqual(self.client.delete(self._url()).status_code, 404)


class TestTheSwitch(MoveBoxTestCase):
    def test_a_copy_that_lands_switches_the_project_and_cleans_the_old_box(self):
        res = self._clone_on_new()
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['state'], 'done')
        self.assertEqual(self._box_id(), self.new.id)
        self.assertEqual(HostWork.objects.get(kind='clone').result, {'head': HEAD})

        # Done at the switch: the old box's cleanup is a note beside it, not a step it waits on.
        status = self.client.get(self._url()).json()
        self.assertEqual(status['state'], 'idle')
        self.assertEqual(status['box']['id'], self.new.id)
        self.assertEqual(
            (status['cleanup']['box_id'], status['cleanup']['state']), (self.old.id, 'queued')
        )

        # The cleanup is the OLD box's, even though the project now lives on the new one.
        self.assertEqual(self._claim(self.new, 'purge').status_code, 204)
        purge = self._claim(self.old, 'purge')
        self.assertEqual(purge.json()['kind'], 'purge')
        self.assertEqual(
            self._result(self.old, purge.json()['work_id'], {'ok': True}).status_code, 200
        )
        after = self.client.get(self._url()).json()
        self.assertEqual((after['state'], after['cleanup']), ('idle', None))

    def test_queued_work_follows_the_project_to_the_new_box(self):
        queued = hw.enqueue(self.project)
        self._clone_on_new()
        self.assertEqual(self._claim(self.old, 'setup').status_code, 204)
        claimed = self._claim(self.new, 'setup')
        self.assertEqual(claimed.json()['work_id'], queued.id)

    def test_running_work_finishes_on_the_old_box(self):
        hw.enqueue(self.project)
        running = self._claim(self.old, 'setup').json()['work_id']
        self._clone_on_new()
        self.assertEqual(self._box_id(), self.new.id)
        done = self._result(self.old, running, {'ok': False, 'error': 'It stopped.'})
        self.assertEqual(done.status_code, 200)
        row = HostWork.objects.get(pk=running)
        self.assertEqual((row.state, row.host_id), (HostWork.State.FAILED, self.old.id))
        self.assertEqual(row.reason, 'It stopped.')

    def test_a_failed_copy_leaves_the_project_on_the_old_box_with_a_named_error(self):
        res = self._clone_on_new(ok=False, error='Branch `main` does not exist on origin.')
        self.assertEqual(res.json()['state'], 'failed')
        self.assertEqual(self._box_id(), self.old.id)
        self.assertFalse(HostWork.objects.filter(kind='purge').exists())
        status = self.client.get(self._url()).json()
        self.assertEqual(status['state'], 'failed')
        self.assertEqual(status['reason'], 'Branch `main` does not exist on origin.')
        # And the old box still serves the project.
        hw.enqueue(self.project)
        self.assertEqual(self._claim(self.old, 'setup').status_code, 200)

    def test_a_copy_that_reports_no_commit_is_a_failure(self):
        self._move()
        work_id = self._claim(self.new, 'clone').json()['work_id']
        self._result(self.new, work_id, {'ok': True})
        self.assertEqual(self._box_id(), self.old.id)
        self.assertEqual(self.client.get(self._url()).json()['reason'], box_move.CLONE_FAILED)

    def test_the_new_box_vanishing_mid_copy_leaves_the_project_put(self):
        self._move()
        work_id = self._claim(self.new, 'clone').json()['work_id']
        HostWork.objects.filter(pk=work_id).update(
            lease_expires_at=timezone.now() - timedelta(seconds=1)
        )
        hw.reclaim()
        self.assertEqual(self._box_id(), self.old.id)
        self.assertEqual(self.client.get(self._url()).json()['reason'], box_move.CLONE_LOST)

    def test_a_cleanup_for_a_deleted_box_never_runs_on_the_live_one(self):
        self._clone_on_new()
        self.old.delete()
        self.assertEqual(self._claim(self.new, 'purge').status_code, 204)
        hw.reclaim()
        purge = HostWork.objects.get(kind='purge')
        self.assertEqual((purge.state, purge.error_kind), (HostWork.State.FAILED, 'box_removed'))
