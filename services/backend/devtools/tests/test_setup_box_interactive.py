"""Setup on a box is interactive the way it is on a laptop: Stop, the transcript, an ask.

Talking to the box mid-run (`say`, `answer`) is `test_setup_box_talk`.

Each test drives the real loop in one process: the page presses (`/setup/capture/`), the box
claims (`/host/next-work/`), says what its agent did (H4) and ends (H5), and the page reads
the stream. The box's half is the HTTP it speaks, not a mock of it -- the agent itself is
`host_agent.tests.test_agent`'s, and the whole chain with a real cage is the scratchpad proof.

Run: infra/scripts/backend_tests.sh devtools.tests.test_setup_box_interactive
"""

from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone

from .. import host_work, setup_follow, setup_store
from ..factories import attach_box, builtin_harness, give_anthropic
from ..models import HostWork, Project, ProjectSetupRecipe, Workspace, WorkspaceMembership
from .test_setup_cloud import _beats_now, _cage_on, _frames, _github_ok

_END = [{'kind': 'http_ok', 'url': 'http://localhost:5173/', 'contains': 'todo'}]
_ASK = {
    'event': 'needs_you',
    'ask': {'kind': 'permission', 'name': 'docker compose up', 'why': 'this starts containers'},
}


def _done_frame(verified=True):
    """What `setup_core.frames.done_frame` makes of a run -- the box sends it with its result."""
    from setup_core.frames import done_frame

    return done_frame(
        {
            'verified': verified,
            'runbook': '# Run it\n\n1. `npm ci`\n',
            'end_check': _END,
            'commands': [{'argv': ['npm', 'ci'], 'exit_code': 0}],
            'end_details': [{'kind': 'http_ok', 'passed': verified, 'detail': 'ok'}],
        }
    )


class BoxSetupTestCase(TestCase):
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
        self.box = attach_box(self.project, last_seen_at=timezone.now(), disk_free_gb=60)
        self.page = Client()
        self.page.force_login(self.user)
        self.seq = 0
        for ctx in (_cage_on(), _github_ok(), _beats_now()):
            self.enterContext(ctx)

    # -- the page ------------------------------------------------------------------------------
    def press(self, body=None):
        return self.page.post(
            f'/api/devtools/setup/capture/?project_id={self.project.id}',
            data=body or {'approve': [], 'note': ''},
            content_type='application/json',
        )

    def status(self):
        return self.page.get(f'/api/devtools/setup/status/?project_id={self.project.id}').json()

    # -- the box -------------------------------------------------------------------------------
    def _box(self, method, path, body=None):
        return getattr(self.client, method)(
            f'/api/devtools/host{path}',
            data=body,
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.box.bearer}',
        )

    def claim(self) -> dict:
        got = self.client.get(
            '/api/devtools/host/next-work/?kinds=setup',
            HTTP_AUTHORIZATION=f'Bearer {self.box.bearer}',
        )
        self.assertEqual(got.status_code, 200)
        return got.json()

    def say(self, work_id, *frames) -> dict:
        self.seq += 1
        body = {'seq': self.seq, 'frames': list(frames), 'phase': 'thinking'}
        return self._box('post', f'/work/{work_id}/progress/', body).json()

    def end(self, work_id, payload):
        return self._box('post', f'/work/{work_id}/result/', payload)


class TestStop(BoxSetupTestCase):
    def test_stop_reaches_the_box_on_its_next_post_and_the_run_ends_stopped(self):
        self.press()
        unit = self.claim()
        self.assertFalse(self.say(unit['work_id'])['cancel'])
        stopped = _frames(self.press({'stop': True}))
        self.assertEqual(stopped[0]['detail'], setup_follow.STOPPING)
        # The channel the box turns into the agent's cancel Event.
        self.assertTrue(self.say(unit['work_id'])['cancel'])
        self.assertTrue(self.status()['running'], 'a stop lands at the next command boundary')
        self.end(unit['work_id'], {'ok': False, 'error_kind': 'stopped'})
        out = self.status()
        self.assertFalse(out['running'])
        # A decision, not a failure: its own state, in the laptop's words.
        self.assertEqual(out['last_attempt']['state'], 'stopped')
        self.assertEqual(out['last_attempt']['reason'], setup_store.STOPPED)

    def test_a_stopped_run_ends_the_stream_the_way_a_stop_does_on_a_laptop(self):
        res = self.press()
        unit = self.claim()
        self.press({'stop': True})
        self.end(unit['work_id'], {'ok': False, 'error_kind': 'stopped'})
        self.assertEqual(
            _frames(res)[-1],
            {'kind': 'done', 'stopped': True, 'detail': setup_store.STOPPED, 'asks': []},
        )

    def test_stopping_a_unit_no_box_has_claimed_ends_it_there(self):
        self.press()
        self.press({'stop': True})
        work = HostWork.objects.get(project=self.project)
        self.assertEqual((work.state, work.error_kind), ('failed', 'stopped'))
        self.assertEqual(self.status()['last_attempt']['state'], 'stopped')


class TestStopOnALostBox(BoxSetupTestCase):
    """Stop is a cancel only a live agent reads. A box reinstalled or gone under a run never
    reads it, so the run ends at the press and says the box went away (real box, 2026-10-03)."""

    def _running(self):
        self.press()
        unit = self.claim()
        row = ProjectSetupRecipe.objects.get(project=self.project)
        row.run_detail = {**(row.run_detail or {}), 'transcript': [{'kind': 'you', 'text': 'go'}]}
        row.save(update_fields=['run_detail'])
        return unit

    def _quiet(self, work_id, s=120):
        lease = timezone.now() + timedelta(seconds=host_work.LEASE_S - s)
        HostWork.objects.filter(pk=work_id).update(lease_expires_at=lease)

    def _assert_box_lost(self, work_id, said):
        self.assertEqual(said[0]['detail'], setup_follow.BOX_LOST)
        work = HostWork.objects.get(pk=work_id)
        self.assertEqual((work.state, work.error_kind), ('failed', 'box_lost'))
        out = self.status()
        self.assertFalse(out['running'])
        self.assertEqual(out['last_attempt']['reason'], setup_follow.BOX_LOST)
        # A reload rebuilds the thread from the transcript: its last word is the box, not you.
        self.assertEqual(
            out['transcript'][-1],
            {'kind': 'state', 'state': 'stopped', 'why': setup_follow.BOX_LOST},
        )

    def _reenrolled(self):
        self.box.rotated_at = timezone.now() + timedelta(seconds=1)
        self.box.save(update_fields=['rotated_at'])

    def test_a_box_reinstalled_under_the_run_and_gone_quiet_ends_it_at_the_press(self):
        unit = self._running()
        self._reenrolled()
        self._quiet(unit['work_id'])
        with mock.patch('devtools.box_code.online', return_value=True):
            said = _frames(self.press({'stop': True}))
        self._assert_box_lost(unit['work_id'], said)

    # A rotation lets the replaced-token agent keep posting and finish its unit, so a
    # re-enrol alone is not a dead holder.
    def test_a_box_reinstalled_under_the_run_but_still_posting_gets_the_cancel(self):
        unit = self._running()
        self._reenrolled()
        with mock.patch('devtools.box_code.online', return_value=True):
            said = _frames(self.press({'stop': True}))
        self.assertEqual(said[0]['detail'], setup_follow.STOPPING)
        work = HostWork.objects.get(pk=unit['work_id'])
        self.assertEqual((work.state, work.cancel_requested), ('running', True))

    def test_an_offline_box_gone_quiet_ends_it_at_the_press(self):
        unit = self._running()
        self._quiet(unit['work_id'])
        with mock.patch('devtools.box_code.online', return_value=False):
            said = _frames(self.press({'stop': True}))
        self._assert_box_lost(unit['work_id'], said)

    def test_a_live_box_still_gets_the_cancel(self):
        unit = self._running()
        self._quiet(unit['work_id'])
        with mock.patch('devtools.box_code.online', return_value=True):
            said = _frames(self.press({'stop': True}))
        self.assertEqual(said[0]['detail'], setup_follow.STOPPING)
        work = HostWork.objects.get(pk=unit['work_id'])
        self.assertEqual((work.state, work.cancel_requested), ('running', True))
        # And a reload still says it is stopping: the server's word, not the tab's memory.
        self.assertTrue(self.status()['stopping'])

    def test_an_offline_box_still_posting_gets_the_cancel(self):
        unit = self._running()
        with mock.patch('devtools.box_code.online', return_value=False):
            self.press({'stop': True})
        work = HostWork.objects.get(pk=unit['work_id'])
        self.assertEqual((work.state, work.cancel_requested), ('running', True))

    # End pressed while the box was still posting is a cancel; a box that dies before reading
    # it is noticed by the page's own status poll, not after the lease (live e2e, 2026-10-03).
    def _stopping(self):
        unit = self._running()
        with mock.patch('devtools.box_code.online', return_value=False):
            said = _frames(self.press({'stop': True}))
        self.assertEqual(said[0]['detail'], setup_follow.STOPPING)
        return unit

    def test_a_box_that_goes_quiet_while_stopping_ends_it_on_the_next_status_read(self):
        unit = self._stopping()
        self._quiet(unit['work_id'])
        with mock.patch('devtools.box_code.online', return_value=False):
            self.assertFalse(self.status()['running'])
        self._assert_box_lost(unit['work_id'], [{'detail': setup_follow.BOX_LOST}])

    def test_a_live_box_while_stopping_is_left_to_acknowledge(self):
        unit = self._stopping()
        self._quiet(unit['work_id'])
        with mock.patch('devtools.box_code.online', return_value=True):
            self.assertTrue(self.status()['stopping'])
        self.assertTrue(self.say(unit['work_id'])['cancel'])
        self.end(unit['work_id'], {'ok': False, 'error_kind': 'stopped'})
        out = self.status()
        self.assertEqual(out['last_attempt']['state'], 'stopped')
        self.assertEqual(out['last_attempt']['reason'], setup_store.STOPPED)

    def test_a_running_unit_nobody_stopped_is_not_ended_by_a_status_read(self):
        unit = self._running()
        self._quiet(unit['work_id'])
        with mock.patch('devtools.box_code.online', return_value=False):
            self.assertTrue(self.status()['running'])
        self.assertEqual(HostWork.objects.get(pk=unit['work_id']).state, 'running')


class TestTranscript(BoxSetupTestCase):
    def test_the_boxs_frames_are_the_pages_transcript_then_its_own_terminal_frame(self):
        res = self.press()
        unit = self.claim()
        self.say(unit['work_id'], {'event': 'scanned', 'where': 'cage'})
        self.say(unit['work_id'], {'event': 'step_started', 'id': 'npm ci', 'argv': ['npm', 'ci']})
        self.say(unit['work_id'], {'event': 'step_finished', 'id': 'npm ci', 'state': 'ok'})
        self.end(
            unit['work_id'],
            {
                'ok': True,
                'runbook': '# Run it\n\n1. `npm ci`\n',
                'plan': {'commands': [{'argv': ['npm', 'ci'], 'exit_code': 0}], 'end_check': _END},
                'verified': True,
                'frame': _done_frame(),
            },
        )
        frames = _frames(res)
        events = [
            f['event'] for f in frames if f['kind'] == 'event' and f['event'] != 'still_working'
        ]
        self.assertEqual(events, ['scanned', 'step_started', 'step_finished'])
        self.assertTrue(all('i' not in f for f in frames), 'the cursor is the server’s own')
        done = frames[-1]
        self.assertEqual(done['kind'], 'done')
        self.assertTrue(done['verified'])
        self.assertEqual(done['report']['steps'][0]['id'], 'npm ci')
        # The box's result handler already wrote the row: no second Save on top of it.
        self.assertTrue(done['stored'])
        self.assertIn('npm ci', self.status()['runbook'])

    def test_the_watch_hands_over_at_its_bound_and_the_hand_over_picks_up_where_it_left(self):
        res = self.press()
        unit = self.claim()
        self.say(unit['work_id'], {'event': 'scanned'})
        with mock.patch.object(setup_follow, 'WATCH_S', 0):
            first = _frames(self.press({'follow': True, 'work_id': unit['work_id'], 'since': 0}))
        del res
        follow = first[-1]
        self.assertEqual(follow['event'], 'follow')
        self.assertEqual(follow['body'], {'follow': True, 'work_id': unit['work_id'], 'since': 1})
        self.say(unit['work_id'], {'event': 'planned', 'steps': 2})
        self.end(unit['work_id'], {'ok': False, 'error': 'it never came up'})
        second = _frames(self.press(follow['body']))
        seen = [f.get('event') for f in second if f['kind'] == 'event']
        self.assertNotIn('scanned', seen, 'a hand-over must not replay what was already shown')
        self.assertIn('planned', seen)
        self.assertEqual(second[-1]['kind'], 'error')


class TestAsk(BoxSetupTestCase):
    def test_an_ask_raised_on_the_box_reaches_the_thread_and_a_yes_rides_the_next_run(self):
        res = self.press()
        unit = self.claim()
        self.assertEqual((unit['note'], unit['approve']), ('', []))
        self.say(unit['work_id'], _ASK)
        self.end(unit['work_id'], {'ok': True, 'verified': False, 'frame': _done_frame(False)})
        asks = [f for f in _frames(res) if f.get('event') == 'needs_you']
        self.assertEqual(asks, [{'kind': 'event', **_ASK}])
        # The person says yes: the laptop's `capture(approvedIds)`, the same body.
        self.press({'approve': ['docker compose up'], 'note': ''})
        again = self.claim()
        self.assertEqual(again['approve'], ['docker compose up'])

    def test_a_press_while_no_box_is_listening_keeps_what_the_person_said(self):
        self.box.last_seen_at = None
        self.box.save(update_fields=['last_seen_at'])
        self.assertEqual(self.press({'approve': ['make db'], 'note': 'uses make'}).status_code, 202)
        work = HostWork.objects.get(project=self.project)
        self.assertEqual(work.params, {'note': 'uses make', 'approve': ['make db']})


class TestNumbering(BoxSetupTestCase):
    def test_frames_are_numbered_as_they_land_and_a_replayed_post_adds_nothing(self):
        self.press()
        unit = self.claim()
        self.say(unit['work_id'], {'event': 'a'}, {'event': 'b'})
        self.seq -= 1
        self.say(unit['work_id'], {'event': 'a'}, {'event': 'b'})
        self.say(unit['work_id'], {'event': 'c'})
        frames = HostWork.objects.get(pk=unit['work_id']).frames
        self.assertEqual([(f['event'], f['i']) for f in frames], [('a', 0), ('b', 1), ('c', 2)])

    def test_the_row_state_list_carries_stopped_and_paused(self):
        self.assertIn('stopped', ProjectSetupRecipe.RunState.values)
        self.assertIn('paused', ProjectSetupRecipe.RunState.values)
