"""What a person reads about their boxes is true: online means online, a deleted project's code
leaves every box, and a copy git refused is said on the checklist.

Real box e2e #3 (2026-09-27):
  * B3 -- the picker and Settings said "Online" for up to fifteen minutes after a box stopped,
    while the checklist (which asks the channel) already said offline;
  * B2 -- deleting a project left its reference clone, setup mirror and runner clone on every
    box that had them;
  * B5 -- a cloud project on a fake token cloned nothing, and the checklist said the box was
    done and the rulebook "Starts on its own".

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_box_honesty
"""

from unittest import mock

from django.utils import timezone

from devtools import box_move, box_rpc
from devtools import host_work as hw
from devtools.models import HostWork, WorkerHost, Workspace

from .test_move_box import HEAD, MoveBoxTestCase
from .test_readiness import _creds
from .test_setup_cloud import _cage_on


class OneRuleForOnline(MoveBoxTestCase):
    def setUp(self):
        super().setUp()
        # Polled a minute ago, so the old rule (last_seen_at within 15 min) said online.
        WorkerHost.objects.filter(pk=self.old.pk).update(last_seen_at=timezone.now())
        self.old.refresh_from_db()
        Workspace.objects.filter(pk=self.project.workspace_id).update(runs_on='box')

    def _surfaces(self):
        ws = self.project.workspace_id
        listed = self.client.get(f'/api/devtools/workspaces/{ws}/boxes/').json()
        moved = self.client.get(self._url()).json()
        with _creds(), _cage_on():
            ready = self.client.get(f'/api/devtools/projects/{self.project.id}/readiness/').json()
        runner = self.client.get(f'/api/devtools/projects/{self.project.id}/runner/').json()
        return (
            next(b['online'] for b in listed if b['id'] == self.old.id),
            moved['box']['online'],
            ready['box']['online'],
            runner['up'],
        )

    def test_a_box_that_stopped_is_offline_everywhere_at_once(self):
        self.assertEqual(self._surfaces(), (False, False, False, False))

    def test_a_box_with_its_channel_up_is_online_everywhere(self):
        box_rpc._client.set(box_rpc.LIVE.format(self.old.id), 'conn', ex=45)
        self.assertEqual(self._surfaces(), (True, True, True, True))

    def test_the_ops_console_agrees(self):
        from opsconsole.boxes import _status

        self.assertEqual(_status(self.old, timezone.now())[0], 'offline')
        box_rpc._client.set(box_rpc.LIVE.format(self.old.id), 'conn', ex=45)
        self.assertEqual(_status(self.old, timezone.now())[0], 'online')


class DeletingAProjectPurgesEveryCopy(MoveBoxTestCase):
    def _delete(self):
        res = self.client.delete(f'/api/devtools/projects/{self.project.id}/')
        self.assertEqual(res.status_code, 204)

    def test_every_box_that_holds_a_copy_is_asked_to_remove_it(self):
        self._clone_on_new()  # the project now lives on `new`; `old` purged its copy already
        purge = self._claim(self.old, 'purge').json()
        self._result(self.old, purge['work_id'], {'ok': True})
        waiting = hw.enqueue(self.project)
        self._delete()
        self.assertFalse(HostWork.objects.filter(pk=waiting.pk).exists())
        queued = HostWork.objects.filter(kind='purge', state='queued')
        self.assertEqual(list(queued.values_list('pinned_to_id', flat=True)), [self.new.id])
        self.assertEqual(self._claim(self.new, 'purge').json()['kind'], 'purge')

    def test_a_box_that_still_had_a_copy_after_a_move_is_asked_too(self):
        self._clone_on_new()  # the old box's purge is still waiting
        self._delete()
        pinned = HostWork.objects.filter(kind='purge', state='queued').values_list(
            'pinned_to_id', flat=True
        )
        self.assertEqual(sorted(pinned), sorted([self.old.id, self.new.id]))

    def test_a_copy_that_lands_after_the_delete_is_purged_where_it_landed(self):
        self._move()
        clone = self._claim(self.new, 'setup,clone,purge').json()
        self._delete()
        self._result(self.new, clone['work_id'], {'ok': True, 'detail': {'head': HEAD}})
        self.assertEqual(self._box_id(), self.old.id)
        self.assertTrue(
            HostWork.objects.filter(kind='purge', state='queued', pinned_to=self.new).exists()
        )


class APurgeOnlyWhereACopyLanded(MoveBoxTestCase):
    """Real box e2e #4: purges queued for boxes that never held a copy, and piled up on boxes
    that were never coming back; a queued purge and a queued copy for one box could race."""

    def _delete(self):
        self.assertEqual(
            self.client.delete(f'/api/devtools/projects/{self.project.id}/').status_code, 204
        )

    def _purges(self):
        return sorted(
            HostWork.objects.filter(kind='purge', state='queued').values_list(
                'pinned_to_id', flat=True
            )
        )

    def test_a_box_whose_only_copy_failed_is_never_asked_to_remove_one(self):
        HostWork.objects.filter(project=self.project).delete()  # nothing has run on `old`
        hw.enqueue(self.project, kind='clone', ref='main', pinned_to=self.old)
        clone = self._claim(self.old, 'clone').json()
        body = {'ok': False, 'error': 'repository not found', 'error_kind': 'clone_failed'}
        self._result(self.old, clone['work_id'], body)
        self._delete()
        self.assertEqual(self._purges(), [])

    def test_a_new_copy_onto_a_box_cancels_the_cleanup_waiting_there(self):
        self._clone_on_new()  # `old` owes a purge now
        self.assertEqual(self._purges(), [self.old.id])
        self.assertEqual(self._move(self.old.id).status_code, 200)
        self.assertEqual(self._purges(), [])
        self.assertEqual(self._claim(self.old, 'clone,purge').json()['kind'], 'clone')

    def test_a_copy_waits_while_a_cleanup_of_the_same_box_runs(self):
        WorkerHost.objects.filter(pk=self.old.pk).update(max_concurrent=2)  # room for both
        self._clone_on_new()
        purge = self._claim(self.old, 'purge').json()
        self.assertEqual(self._move(self.old.id).status_code, 200)
        # Side by side, the purge could delete the copy as it lands.
        self.assertEqual(self._claim(self.old, 'clone,purge').status_code, 204)
        self._result(self.old, purge['work_id'], {'ok': True})
        self.assertEqual(self._claim(self.old, 'clone,purge').json()['kind'], 'clone')


class ACopyGitRefusedIsSaid(MoveBoxTestCase):
    def setUp(self):
        super().setUp()
        box_rpc._client.set(box_rpc.LIVE.format(self.old.id), 'conn', ex=45)
        HostWork.objects.filter(project=self.project).delete()
        self.copy = hw.enqueue(self.project, kind='clone', ref='main', pinned_to=self.old)
        claimed = self._claim(self.old, 'setup,clone,purge').json()
        self._result(
            self.old,
            claimed['work_id'],
            {
                'ok': False,
                'error': 'fatal: Authentication failed for https://github.com/o/acme.git/',
                'error_kind': 'clone_failed',
            },
        )

    def _steps(self, creds=True):
        with _creds(creds), _cage_on():
            body = self.client.get(f'/api/devtools/projects/{self.project.id}/readiness/').json()
        return {s['key']: s for s in body['steps']}

    def test_the_box_step_fails_with_gits_reason_not_online(self):
        box = self._steps()['box']
        self.assertEqual(box['state'], 'failed')
        self.assertIn("Couldn't copy o/acme onto old", box['detail'] + box['reason'])
        self.assertIn('Authentication failed', box['detail'] + box['reason'])

    def test_setup_offers_no_start_over_a_copy_git_refused(self):
        """Start setup after the copy failed was a press that could only fail the same way."""
        setup = self._steps()['setup']
        self.assertEqual((setup['state'], setup['action']), ('blocked', None))
        self.assertEqual(setup['detail'], 'Waiting for the code on old')
        self.assertIn('Authentication failed', setup['reason'])

    def test_the_rulebook_does_not_promise_to_start_without_credentials(self):
        rulebook = self._steps(creds=False)['rulebook']
        self.assertEqual(rulebook['detail'], 'Starts once GitHub and Anthropic are connected.')

    def test_saving_credentials_tries_the_copy_again(self):
        with mock.patch('devtools.api._revalidate_credential'):
            res = self.client.put(
                f'/api/devtools/projects/{self.project.id}/credentials/',
                data={'anthropic_key': 'sk-ant-real'},
                content_type='application/json',
            )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertTrue(
            HostWork.objects.filter(kind='clone', state='queued', pinned_to=self.old).exists()
        )
        self.assertIsNone(box_move.copy_failed(self.project))

    def test_a_copy_that_later_lands_clears_it(self):
        box_move.retry_copy(self.project)
        claimed = self._claim(self.old, 'setup,clone,purge').json()
        self._result(self.old, claimed['work_id'], {'ok': True, 'detail': {'head': HEAD}})
        self.assertEqual(self._steps()['box']['state'], 'done')


class AFailedMoveIsOnTheChecklist(MoveBoxTestCase):
    """Settings said the move failed; the checklist said the box was fine (e2e #4)."""

    def setUp(self):
        super().setUp()
        WorkerHost.objects.filter(pk=self.old.pk).update(last_seen_at=timezone.now())
        box_rpc._client.set(box_rpc.LIVE.format(self.old.id), 'conn', ex=45)

    def _box_step(self):
        with _creds(), _cage_on():
            body = self.client.get(f'/api/devtools/projects/{self.project.id}/readiness/').json()
        return next(s for s in body['steps'] if s['key'] == 'box')

    def test_a_move_whose_copy_failed_says_so_and_where_the_project_still_is(self):
        self._clone_on_new(ok=False, error='repository not found', error_kind='clone_failed')
        box = self._box_step()
        self.assertEqual(
            (box['state'], box['detail']), ('failed', 'The move didn’t happen · still on old')
        )
        self.assertIn('repository not found', box['reason'])

    def test_a_move_the_person_cancelled_is_not_a_failure(self):
        self._move()
        self._claim(self.new, 'clone')  # claimed, and `new` has no channel: cancel ends it
        self.assertEqual(self.client.delete(self._url()).status_code, 200)
        self.assertEqual(self._box_step()['state'], 'done')
