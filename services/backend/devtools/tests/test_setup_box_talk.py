"""Talking to setup on a box while it runs: the laptop's conversation, carried over H4.

A message (`say`) or an answer to a live unit waits on it and rides the answer to the box's
next beat until the box acks it -- at least once -- and the same unit carries on: nothing is
stopped and queued again. The box's frames become the transcript `/setup/status/` serves in the
laptop's keys, a verified result mid-run is recorded without ending the unit, and a
conversation that paused is picked up by the next message with its thread and digest.

Run: infra/scripts/backend_tests.sh devtools.tests.test_setup_box_talk
"""

from ..factories import builtin_harness, give_anthropic
from ..models import HostWork, Project, ProjectSetupRecipe
from .test_setup_box_interactive import _END, BoxSetupTestCase
from .test_setup_cloud import _frames

_QUESTION = {
    'event': 'needs_you',
    'ask': {
        'id': 'ask-1',
        'kind': 'question',
        'question': 'Fake the database?',
        'options': ['yes, sqlite', 'no'],
        'recommended': 'yes, sqlite',
    },
}


class BoxTalkCase(BoxSetupTestCase):
    def beat(self, work_id, *frames, **extra) -> dict:
        self.seq += 1
        body = {'seq': self.seq, 'frames': list(frames), 'phase': 'thinking', **extra}
        return self._box('post', f'/work/{work_id}/progress/', body).json()


class TestAMessageReachesTheLiveRun(BoxTalkCase):
    def test_a_message_mid_run_rides_the_boxs_next_beat_and_starts_nothing(self):
        self.press()
        unit = self.claim()
        res = self.press({'say': 'the app runs on port 5174'})
        self.assertEqual(res.status_code, 202)
        self.assertTrue(res.json()['delivered'])
        inbox = self.beat(unit['work_id'])['inbox']
        self.assertEqual(inbox, [{'id': 1, 'kind': 'say', 'text': 'the app runs on port 5174'}])
        self.assertEqual(HostWork.objects.filter(project=self.project).count(), 1)
        self.assertFalse(self.beat(unit['work_id'], inbox_ack=1)['cancel'])

    def test_delivery_is_at_least_once_until_the_box_acks_it(self):
        self.press()
        unit = self.claim()
        self.press({'say': 'use yarn'})
        first = self.beat(unit['work_id'])['inbox']
        again = self.beat(unit['work_id'])['inbox']
        self.assertEqual(first, again, 'an unacked message was dropped')
        self.assertEqual(self.beat(unit['work_id'], inbox_ack=1)['inbox'], [])
        self.press({'say': 'and fake the database'})
        later = self.beat(unit['work_id'], inbox_ack=1)['inbox']
        self.assertEqual([(i['id'], i['text']) for i in later], [(2, 'and fake the database')])

    def test_an_answer_continues_the_same_unit(self):
        self.press()
        unit = self.claim()
        self.beat(unit['work_id'], _QUESTION)
        self.assertEqual(
            [a['question'] for a in self.status()['pending_asks']], ['Fake the database?']
        )
        res = self.press({'answer': {'id': 'ask-1', 'value': 'yes, sqlite'}})
        self.assertEqual(res.status_code, 202)
        item = self.beat(unit['work_id'])['inbox'][0]
        self.assertEqual(
            (item['kind'], item['ask_id'], item['value']), ('answer', 'ask-1', 'yes, sqlite')
        )
        self.assertIn('"Fake the database?" was answered: yes, sqlite', item['text'])
        # The box hands it to the conversation, which says so; the question is then closed.
        self.beat(unit['work_id'], {'event': 'answered', 'id': 'ask-1', 'value': 'yes, sqlite'})
        self.assertEqual(self.status()['pending_asks'], [])
        self.assertEqual(HostWork.objects.filter(project=self.project).count(), 1)

    def test_a_message_before_any_box_took_the_run_waits_on_it(self):
        self.press()
        self.assertEqual(self.press({'say': 'use yarn'}).status_code, 202)
        unit = self.claim()
        self.assertEqual(self.beat(unit['work_id'])['inbox'][0]['text'], 'use yarn')

    def test_a_message_with_nothing_running_starts_a_run_that_leads_with_it(self):
        _frames(self.press({'say': 'fake the database, docs at https://example.test'}), limit=1)
        unit = self.claim()
        self.assertEqual(unit['note'], 'fake the database, docs at https://example.test')
        self.assertTrue(unit['echo'])


class TestTheTranscript(BoxTalkCase):
    def test_first_time_is_true_only_before_anything_happened(self):
        body = self.status()
        self.assertTrue(body['first_time'])
        self.assertEqual(
            (body['transcript'], body['pending_asks'], body['state']), ([], [], 'idle')
        )
        self.press()
        self.assertFalse(self.status()['first_time'])

    def test_i_will_tell_you_how_is_remembered_and_starts_nothing(self):
        res = self.press({'mode': 'tell'})
        self.assertEqual((res.status_code, res.json()), (200, {'mode': 'tell'}))
        body = self.status()
        self.assertEqual((body['first_time'], body['mode']), (False, 'tell'))
        self.assertFalse(body['running'])
        self.assertEqual(HostWork.objects.filter(project=self.project).count(), 0)
        _frames(self.press({'say': 'fake the database'}), limit=1)
        self.assertEqual(self.status()['mode'], '')

    def test_status_rebuilds_the_thread_from_the_boxs_frames_in_the_laptops_keys(self):
        self.press()
        unit = self.claim()
        self.beat(
            unit['work_id'],
            {'event': 'you_said', 'text': 'it is a vite app'},
            {'event': 'said', 'text': 'Reading package.json.'},
            {'event': 'step_finished', 'id': 'npm ci', 'state': 'ok'},
            _QUESTION,
            {'event': 'waiting', 'pending': [_QUESTION['ask']], 'frame': None},
        )
        body = self.status()
        self.assertEqual(
            [e['kind'] for e in body['transcript']], ['you', 'said', 'step', 'ask', 'state']
        )
        self.assertEqual(body['state'], 'waiting_for_you')
        self.assertEqual(body['pending_asks'][0]['id'], 'ask-1')
        self.assertTrue(body['running'])


class TestCheckpointAndPause(BoxTalkCase):
    def test_a_verified_result_mid_run_is_recorded_and_the_unit_carries_on(self):
        self.press()
        unit = self.claim()
        checkpoint = {
            'ok': True,
            'runbook': '# Run it\n\n1. `npm ci`\n',
            'plan': {'commands': [{'argv': ['npm', 'ci'], 'exit_code': 0}], 'end_check': _END},
            'verified': True,
            'commit': 'c0ffee',
        }
        answer = self.beat(unit['work_id'], checkpoint=checkpoint)
        self.assertEqual(answer['recorded'], {'stored': True, 'why': ''})
        body = self.status()
        self.assertIn('npm ci', body['runbook'])
        self.assertTrue(body['running'], 'the checkpoint ended the conversation')

    def test_an_unverified_checkpoint_records_nothing(self):
        self.press()
        unit = self.claim()
        answer = self.beat(unit['work_id'], checkpoint={'ok': True, 'verified': False})
        self.assertIsNone(answer['recorded'])
        self.assertEqual(self.status()['runbook'], '')

    def test_a_paused_conversation_resumes_on_the_next_message_with_its_thread(self):
        res = self.press({'say': 'use sqlite'})
        unit = self.claim()
        self.beat(
            unit['work_id'],
            {'event': 'you_said', 'text': 'use sqlite'},
            {'event': 'said', 'text': 'Which port?'},
            {'event': 'paused', 'digest': 'The person said:\n- use sqlite'},
        )
        self.end(unit['work_id'], {'ok': False, 'error_kind': 'paused', 'frame': {}})
        last = _frames(res)[-1]
        self.assertTrue(last['paused'])
        body = self.status()
        self.assertEqual((body['state'], body['last_attempt']['state']), ('paused', 'paused'))
        self.assertFalse(body['running'])

        _frames(self.press({'say': 'port 5174'}), limit=1)
        again = self.claim()
        self.assertEqual((again['note'], again['echo']), ('port 5174', True))
        self.assertEqual(again['digest'], 'The person said:\n- use sqlite')
        kept = ProjectSetupRecipe.objects.get(project=self.project).run_detail['transcript']
        self.assertEqual(kept[0], {'kind': 'you', 'text': 'use sqlite'})


class TestAMessageAfterStopOpensTheNextRun(BoxTalkCase):
    """ "Stop, do X instead" is the core gesture. What is said while the Stop lands is never
    handed to the run that is stopping -- it would be heard and thrown away -- and never lost:
    it waits as the opening of the next run, and the page shows it waiting."""

    def test_it_is_kept_not_delivered_and_the_next_run_leads_with_it(self):
        self.press()
        unit = self.claim()
        self.press({'stop': True})
        res = self.press({'say': 'use sqlite instead'})
        self.assertEqual((res.status_code, res.json()), (202, {'next': True}))
        self.assertEqual(self.beat(unit['work_id'])['inbox'], [])
        self.assertEqual(self.status()['queued_messages'], ['use sqlite instead'])
        self.end(unit['work_id'], {'ok': False, 'error_kind': 'stopped'})
        self.assertEqual(self.status()['queued_messages'], ['use sqlite instead'])
        _frames(self.press({'say': ''}), limit=1)
        nxt = self.claim()
        self.assertEqual((nxt['note'], nxt['echo']), ('use sqlite instead', True))
        self.assertEqual(self.status()['queued_messages'], [])

    def test_a_second_message_joins_the_first(self):
        self.press()
        unit = self.claim()
        self.press({'stop': True})
        self.press({'say': 'use sqlite instead'})
        self.press({'say': 'and port 4001'})
        self.end(unit['work_id'], {'ok': False, 'error_kind': 'stopped'})
        _frames(self.press({'say': 'go'}), limit=1)
        self.assertEqual(self.claim()['note'], 'use sqlite instead\n\nand port 4001\n\ngo')

    def test_an_old_desktop_still_starting_with_replace_is_not_refused(self):
        _frames(self.press({'say': 'fake it', 'replace': True, 'started': 'x'}), limit=1)
        self.assertEqual(self.claim()['note'], 'fake it')


class TestAConversationWaitingForThePersonHoldsNoSlot(BoxTalkCase):
    """Only a WORKING conversation holds one of the box's slots. Waiting for an answer, or done
    and open for follow-ups, it keeps its container but lets the box's other work through."""

    def setUp(self):
        super().setUp()
        from ..models import WorkerHost

        WorkerHost.objects.filter(pk=self.box.pk).update(max_concurrent=1)
        self.other = Project.objects.create(
            harness=builtin_harness('claude'),
            name='b',
            owner=self.user,
            workspace=self.workspace,
            github_repo='acme/b',
            box=self.box,
        )
        give_anthropic(self.other)

    def _claim_other(self):
        from .. import host_work

        host_work.enqueue_once(self.other)
        return self.client.get(
            '/api/devtools/host/next-work/?kinds=setup',
            HTTP_AUTHORIZATION=f'Bearer {self.box.bearer}',
        ).status_code

    def test_a_working_conversation_holds_the_slot(self):
        self.press()
        self.claim()
        self.assertEqual(self._claim_other(), 204)

    def test_a_conversation_waiting_for_the_person_lets_other_work_through(self):
        self.press()
        unit = self.claim()
        self.seq += 1
        self._box(
            'post',
            f'/work/{unit["work_id"]}/progress/',
            {'seq': self.seq, 'frames': [], 'phase': 'waiting_for_you'},
        )
        self.assertEqual(self._claim_other(), 200)

    def test_the_checklist_says_it_is_waiting_for_the_person_not_working(self):
        from .. import readiness

        self.press()
        unit = self.claim()
        self.seq += 1
        waiting = {'event': 'waiting', 'pending': [_QUESTION['ask']]}
        self._box(
            'post',
            f'/work/{unit["work_id"]}/progress/',
            {'seq': self.seq, 'frames': [_QUESTION, waiting], 'phase': 'waiting_for_you'},
        )
        step = readiness._setup(self.project, {'online': True, 'last_seen_at': 'x'})
        self.assertEqual((step['state'], step['title']), ('waiting', 'Waiting for your answer'))
        self.assertNotIn('min so far', step['detail'])
