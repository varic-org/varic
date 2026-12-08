"""Setup's live status, always visible and answered with no model (R733): the box posts a
snapshot on every beat, `/setup/status/` serves it, the stream sends it when it changes, and a
typed "what's the status?" is answered from it at once -- written to the transcript, never sent
to the box.

Run: infra/scripts/backend_tests.sh devtools.tests.test_setup_live_status
"""

import json
import time
from unittest import mock

from django.utils import timezone

from setup_core import transcript as tx

from .. import setup_follow, setup_live
from ..models import HostWork, ProjectSetupRecipe
from .test_setup_box_talk import _QUESTION, BoxTalkCase

SNAP = {
    'state': 'working',
    'command': 'npm install',
    'command_s': 12,
    'done': 2,
    'failed': 1,
    'last_failed': 'npm test',
    'questions': 1,
    'elapsed_s': 370,
    'left_s': 540,
}


class TestTheSnapshot(BoxTalkCase):
    def test_a_beat_keeps_the_latest_and_status_serves_it(self):
        self.press()
        unit = self.claim()
        self.beat(unit['work_id'], status={**SNAP, 'done': 1})
        self.beat(unit['work_id'], status=SNAP)
        live = self.status()['live_status']
        self.assertEqual({k: live[k] for k in SNAP}, SNAP)
        self.assertGreater(live['at'], 0)
        self.assertEqual(len(HostWork.objects.get(pk=unit['work_id']).frames), 0, 'not a frame')

    def test_nothing_live_serves_none(self):
        self.assertEqual(self.status()['live_status'], {})

    def test_the_stream_sends_it_when_it_changes(self):
        self.press()
        unit = self.claim()
        self.beat(unit['work_id'], status=SNAP)
        frames = []
        for line in setup_follow.watch(unit['work_id'], deadline=time.monotonic()):
            frames.append(json.loads(line.split('data: ', 1)[1]))
        live = [f for f in frames if f.get('event') == 'live_status']
        self.assertEqual(len(live), 1)
        self.assertEqual(live[0]['status']['command'], 'npm install')


class TestAStatusQuestion(BoxTalkCase):
    def test_it_is_answered_at_once_and_the_box_never_hears_it(self):
        self.press()
        unit = self.claim()
        self.beat(unit['work_id'], status=SNAP)
        res = self.press({'replies': True, 'say': "  What's the status? "})
        self.assertEqual(res.status_code, 202)
        reply = res.json()['status_reply']
        self.assertEqual(
            reply,
            'Running for 6m 10s, 9m 00s left.\n'
            'Now: running `npm install`.\n'
            '2 done, 1 failed — last failed: `npm test`.\n'
            '1 question waiting for you.',
        )
        self.assertEqual(self.beat(unit['work_id'])['inbox'], [])
        last = self.status()['transcript'][-1]
        self.assertEqual(
            (last['kind'], last['asked'], last['text']), ('status', "What's the status?", reply)
        )

    def test_a_client_that_does_not_say_it_renders_replies_gets_the_old_path(self):
        self.press()
        unit = self.claim()
        self.beat(unit['work_id'], status=SNAP)
        res = self.press({'say': 'status'})
        self.assertEqual(res.json(), {'delivered': True})
        self.assertEqual([m['text'] for m in self.beat(unit['work_id'])['inbox']], ['status'])

    def test_only_a_status_shaped_message_is_answered_here(self):
        self.press()
        unit = self.claim()
        self.beat(unit['work_id'], status=SNAP)
        res = self.press({'replies': True, 'say': 'the status page is broken, fix it'})
        self.assertEqual(res.json(), {'delivered': True})
        self.assertEqual(len(self.beat(unit['work_id'])['inbox']), 1)

    def test_the_tight_set(self):
        for said in ('status', 'where are you?', "how's it going", 'any update?',
                     'How’s it going?', "what's the status"):  # fmt: skip
            self.assertTrue(setup_live.asked(said), said)
        for said in ('status of the db?', 'update', 'Progress.', 'what is wrong', ''):
            self.assertFalse(setup_live.asked(said), said)

    def test_no_failures_and_no_questions(self):
        self.press()
        unit = self.claim()
        snap = {**SNAP, 'failed': 0, 'last_failed': '', 'questions': 0, 'command': ''}
        self.beat(unit['work_id'], status=snap)
        reply = self.press({'replies': True, 'say': 'status'}).json()['status_reply']
        self.assertIn('Now: thinking.', reply)
        self.assertIn('2 done, 0 failed.', reply)
        self.assertIn('No questions open.', reply)

    def test_a_claimed_run_with_no_snapshot_yet_is_starting(self):
        self.press()
        self.claim()
        reply = self.press({'replies': True, 'say': 'status'}).json()['status_reply']
        self.assertEqual(reply, setup_live.STARTING)

    def test_a_snapshot_gone_quiet_cannot_be_read(self):
        self.press()
        unit = self.claim()
        self.beat(unit['work_id'], status=SNAP)
        HostWork.objects.filter(pk=unit['work_id']).update(live_status={**SNAP, 'at': 1.0})
        reply = self.press({'replies': True, 'say': 'status'}).json()['status_reply']
        self.assertEqual(reply, setup_live.UNREADABLE)

    def test_a_unit_no_box_has_claimed_says_it_is_queued_and_why(self):
        self.press()
        HostWork.objects.filter(project=self.project).update(reason='No worker is online.')
        reply = self.press({'replies': True, 'say': 'status'}).json()['status_reply']
        self.assertEqual(reply, f'{setup_live.QUEUED} No worker is online.')

    def test_nothing_running_says_so_and_starts_nothing(self):
        ProjectSetupRecipe.objects.create(
            project=self.project,
            run_state=ProjectSetupRecipe.RunState.FAILED,
            run_ended_at=timezone.now(),
        )
        with mock.patch.object(setup_live, '_ago', return_value='5 minutes ago'):
            res = self.press({'replies': True, 'say': 'status?'})
        self.assertEqual(res.status_code, 202)
        self.assertEqual(
            res.json()['status_reply'], 'Nothing is running. The last run failed 5 minutes ago.'
        )
        self.assertEqual(HostWork.objects.filter(project=self.project).count(), 0)

    def test_a_turn_that_ended_is_not_running(self):
        self.press()
        unit = self.claim()
        self.beat(unit['work_id'], status={**SNAP, 'state': 'done'})
        reply = self.press({'replies': True, 'say': 'status'}).json()['status_reply']
        self.assertTrue(reply.startswith('Nothing is running.'), reply)


class TestTheExchangeMovesNothing(BoxTalkCase):
    """A status exchange is kept in the thread, and is no word the run said or heard."""

    def test_a_project_that_never_ran_is_still_first_time(self):
        self.press({'replies': True, 'say': 'status?'})
        body = self.status()
        self.assertEqual((body['state'], body['first_time']), ('idle', True))
        self.assertEqual([e['kind'] for e in body['transcript']], ['status'])

    def test_a_turn_that_ended_stays_done(self):
        self.press()
        unit = self.claim()
        self.beat(
            unit['work_id'], {'event': 'done', 'frame': None}, status={**SNAP, 'state': 'done'}
        )
        self.assertEqual(self.status()['state'], 'done')
        self.press({'replies': True, 'say': 'status'})
        self.assertEqual(self.status()['state'], 'done')

    def test_the_next_runs_digest_never_hears_it(self):
        self.press({'replies': True, 'say': 'status'})
        history = ProjectSetupRecipe.objects.get(project=self.project).run_detail['transcript']
        self.assertEqual(tx.digest(history), '')
        self.assertEqual(
            tx.state([*history, {'kind': 'state', 'state': 'paused'}], False), 'paused'
        )


class TestAnOpenQuestionTakesTheWords(BoxTalkCase):
    def test_while_a_question_is_open_even_status_goes_to_the_run(self):
        self.press()
        unit = self.claim()
        waiting = {'event': 'waiting', 'pending': [_QUESTION['ask']], 'frame': None}
        self.beat(unit['work_id'], _QUESTION, waiting, status={**SNAP, 'state': 'waiting_for_you'})
        for said in ('status', 'update'):
            self.assertEqual(
                self.press({'replies': True, 'say': said}).json(), {'delivered': True}, said
            )
        self.assertEqual(len(self.beat(unit['work_id'])['inbox']), 2)
        self.assertEqual(self.status()['state'], 'waiting_for_you')
