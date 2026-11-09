"""What the real-box e2e of interactive setup broke (2026-09-27), each as the person meets it.

- An ask outlives the run that raised it: the terminal frame carries it, and `/setup/status/`
  serves it after a reload, until a press answers or skips it (H3).
- A yes re-runs under the note of the run that asked, with the yes on the new unit (H2).
- Answering WHILE the run is still going reaches THAT run, nothing is replaced (H1).
- A run the person stopped never ends "the box stopped answering" (M2).
- A re-run over a saved setup keeps the checklist's setup step done (rail, LOW).

Run: infra/scripts/backend_tests.sh devtools.tests.test_setup_box_interactive_2
"""

from datetime import timedelta

from django.utils import timezone

from .. import host_work, readiness, setup_store
from ..models import HostWork, ProjectSetupRecipe
from .test_setup_box_interactive import _ASK, BoxSetupTestCase, _done_frame
from .test_setup_cloud import _frames

_REFUSED_DASH_E = {
    'argv': ['node', '-e', "require('fs').writeFileSync('seeded.txt','ok')"],
    'verdict': 'ask',
    'refused': '`node` is being handed a program as a string',
}


class TestTheQuestionStays(BoxSetupTestCase):
    def test_the_terminal_frame_carries_the_ask_even_when_the_run_verified(self):
        res = self.press()
        unit = self.claim()
        self.say(unit['work_id'], _ASK)
        self.end(unit['work_id'], {'ok': True, 'verified': True, 'frame': _done_frame(True)})
        last = _frames(res)[-1]
        self.assertEqual(last['kind'], 'done')
        self.assertEqual([a['name'] for a in last['asks']], ['docker compose up'])

    def test_a_refused_command_in_the_runs_own_log_is_an_ask_on_its_frame(self):
        from setup_core.frames import done_frame

        frame = done_frame({'verified': False, 'commands': [_REFUSED_DASH_E]})
        self.assertEqual(frame['asks'][0]['name'], ' '.join(_REFUSED_DASH_E['argv']))
        self.assertEqual(frame['asks'][0]['kind'], 'permission')

    def test_after_a_reload_status_still_asks_until_a_press_answers_it(self):
        self.press()
        unit = self.claim()
        self.say(unit['work_id'], _ASK)
        self.end(unit['work_id'], {'ok': False, 'error_kind': 'stopped'})
        self.assertEqual([a['name'] for a in self.status()['asks']], ['docker compose up'])
        self.press({'approve': ['docker compose up'], 'note': ''})
        self.assertNotIn('asks', self.status(), 'the answering press claimed the slot')


class TestTheYesKeepsTheNote(BoxSetupTestCase):
    def test_a_yes_with_no_note_reruns_under_the_asking_runs_note(self):
        self.press({'approve': [], 'note': 'the app listens on 5174'})
        unit = self.claim()
        self.say(unit['work_id'], _ASK)
        self.end(unit['work_id'], {'ok': True, 'verified': False, 'frame': _done_frame(False)})
        self.press({'approve': ['docker compose up'], 'note': ''})
        again = self.claim()
        self.assertEqual(again['approve'], ['docker compose up'])
        self.assertEqual(again['note'], 'the app listens on 5174')

    def test_a_note_sent_with_the_yes_is_the_one_used(self):
        self.press({'approve': [], 'note': 'old'})
        unit = self.claim()
        self.end(unit['work_id'], {'ok': True, 'verified': False, 'frame': _done_frame(False)})
        self.press({'approve': ['make db'], 'note': 'new'})
        self.assertEqual(self.claim()['note'], 'new')


class TestAnsweringMidRun(BoxSetupTestCase):
    def test_an_answer_while_the_run_is_going_reaches_that_run_and_replaces_nothing(self):
        self.press({'approve': [], 'note': 'use pnpm'})
        unit = self.claim()
        ask = {**_ASK['ask'], 'id': 'ask-1', 'question': 'Allow `docker compose up`?'}
        self.say(unit['work_id'], {'event': 'needs_you', 'ask': ask})
        res = self.press({'answer': {'id': 'ask-1', 'value': 'yes'}})
        self.assertEqual(res.status_code, 202)
        beat = self.say(unit['work_id'])
        self.assertEqual(
            [(i['kind'], i['ask_id'], i['value']) for i in beat['inbox']],
            [('answer', 'ask-1', 'yes')],
        )
        self.assertFalse(beat['cancel'], 'the answer stopped the run it answers')
        self.assertEqual(HostWork.objects.filter(project=self.project).count(), 1)


class TestAStoppedRunIsNeverLost(BoxSetupTestCase):
    def test_a_stopped_unit_whose_box_went_quiet_ends_stopped_not_host_lost(self):
        self.press()
        unit = self.claim()
        self.press({'stop': True})
        HostWork.objects.filter(pk=unit['work_id']).update(
            lease_expires_at=timezone.now() - timedelta(seconds=1)
        )
        host_work.reclaim()
        work = HostWork.objects.get(pk=unit['work_id'])
        self.assertEqual(work.error_kind, 'stopped')
        self.assertEqual(self.status()['last_attempt']['state'], 'stopped')
        self.assertEqual(self.status()['last_attempt']['reason'], setup_store.STOPPED)

    def test_a_unit_nobody_stopped_is_still_host_lost(self):
        self.press()
        unit = self.claim()
        HostWork.objects.filter(pk=unit['work_id']).update(
            lease_expires_at=timezone.now() - timedelta(seconds=1)
        )
        host_work.reclaim()
        self.assertEqual(HostWork.objects.get(pk=unit['work_id']).error_kind, 'host_lost')


class TestTheRailHoldsItsTick(BoxSetupTestCase):
    def setup_step(self):
        box = readiness.readiness(self.project)
        return next(s for s in box['steps'] if s['key'] == 'setup')

    def test_a_rerun_over_a_saved_setup_keeps_the_step_done(self):
        ProjectSetupRecipe.objects.update_or_create(
            project=self.project, defaults={'runbook': '# run', 'verified_status': 'ok'}
        )
        self.press()
        self.claim()
        step = self.setup_step()
        self.assertEqual(step['state'], 'done')
        self.assertIn('Re-checking', step['detail'])

    def test_a_first_run_is_still_running(self):
        self.press()
        self.claim()
        self.assertEqual(self.setup_step()['state'], 'running')
