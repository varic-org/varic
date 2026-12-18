"""Setup has to make it work (a real run, 2026-10-04): a run ended "done" over a crashed
app, five turns repeated one stale verdict, and the reason blamed a stop that had been undone.

- A stop followed by a start of the same thing is not what failed the check.
- What the agent is sent back carries the end check's own failure, whatever else was wrong.
- A failed verdict nobody could correct while a card was open is corrected once it is answered.
- A turn with no new result gets the check again: the verdict is the app as it is now.
- Corrections answer work, inside one limit per message from the person; a question it only
  answered, and a message telling it to finish, are never sent back.
- A check that passes after a fix is verified on the runbook as it now stands, not the old one.

Every command here is a `sleep`, a `true`, a `false`, a `tail` or a write of a `zz-` canary
inside the temp workspace.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_must_work -v
"""

from __future__ import annotations

import json
import os
import time
import types
import unittest
from unittest import mock

from setup_core import predicates
from setup_core.frames import done_frame
from setup_engine import agent as setup_agent
from setup_engine import verdict
from setup_engine.budget import MAX_CORRECTIONS
from setup_engine.tests.test_conversation import _Harness

NEVER = {'kind': 'file_exists', 'path': 'zz-ready.txt'}
MISSING = 'zz-ready.txt was never written'
LIMIT = MAX_CORRECTIONS['manual']


def _result(checks=(NEVER,)):
    body = json.dumps({'end_check': list(checks)})
    return f'# Run it\n\nsteps\n\n```setup-result\n{body}\n```'


def _shell(log, stopped, mark=0):
    return types.SimpleNamespace(log=log, stopped=stopped, mark=mark)


def _ready(s):
    s.shell.call('write_file', {'path': 'zz-ready.txt', 'content': 'up'})


UP = {'argv': ['docker', 'compose', 'up'], 'background': 'stack', 'pid': 1}


class AStopThatWasUndoneIsNotBlamedTest(unittest.TestCase):
    """Fake logs only: nothing here runs."""

    def _left(self, *after):
        return verdict.stopped_own(_shell([UP, *after], [(1, 'stack')]))

    def test_containers_started_again_after_the_stop(self):
        # The run itself: `docker-compose` stopped, a `down`, then `up -d` on another file.
        down = {'argv': ['docker', 'compose', 'down'], 'exit_code': 0}
        up = {
            'argv': ['docker', 'compose', '-f', 'docker-compose.dev.yml', 'up', '-d'],
            'exit_code': 0,
        }
        self.assertEqual(self._left(down, up, {'write': '.env', 'bytes': 9}), [])

    def test_a_restart_under_the_same_name_or_with_the_same_command(self):
        dev = ['npm', 'run', 'dev']
        for again in (
            {'argv': dev, 'background': 'web', 'pid': 2},
            {'argv': [*dev, '--', '--port', '3001'], 'background': 'web2', 'pid': 2},
        ):
            log = [{'argv': dev, 'background': 'web', 'pid': 1}, again]
            self.assertEqual(verdict.stopped_own(_shell(log, [(1, 'web')])), [], again)

    def test_a_stop_left_stopped_is_still_named(self):
        ps = {'argv': ['docker', 'compose', 'ps'], 'exit_code': 0}
        failed = {'argv': ['docker', 'compose', 'up', '-d'], 'exit_code': 1}
        other = {'argv': ['npm', 'run', 'dev'], 'background': 'web', 'pid': 2}
        self.assertEqual(self._left(ps, failed, other), ['stack'])

    def test_what_does_not_bring_the_stack_back_does_not_undo_the_stop(self):
        for argv in (
            ['docker', 'compose', 'run', '--rm', 'web', 'python', 'manage.py', 'migrate'],
            ['docker', 'compose', '-p', 'zz-other', '-f', 'zz-other.yml', 'up', '-d'],
            ['docker', 'compose', 'up', '-d', 'db'],
            ['docker', 'run', '--rm', 'hello-world'],
            ['docker', 'compose', 'create'],
        ):
            self.assertEqual(self._left({'argv': argv, 'exit_code': 0}), ['stack'], argv)
        logs = {'argv': ['docker', 'compose', 'logs', '-f'], 'background': 'logs', 'pid': 2}
        self.assertEqual(self._left(logs), ['stack'])

    def test_a_stop_from_an_earlier_message_is_not_this_ones(self):
        log = [{'argv': ['sleep', '30'], 'background': 'web', 'pid': 1}]
        self.assertEqual(verdict.stopped_own(_shell(log, [(1, 'web')], mark=2)), [])


class TheComplaintCarriesTheRealFailureTest(unittest.TestCase):
    DOWN = {'kind': 'http_ok', 'passed': False, 'detail': 'http://localhost:8888/ did not answer'}

    def test_the_end_check_detail_is_sent_even_beside_another_problem(self):
        said = verdict.complaint(
            {'problems': ['stopped `web` before the check'], 'end_details': [self.DOWN]}
        )
        self.assertIn('http://localhost:8888/ did not answer', said)
        self.assertIn('stopped `web`', said)

    def test_services_that_exited_are_named(self):
        said = verdict.complaint(
            {'problems': [], 'end_details': [self.DOWN], 'exited': ['`worker` exited (code 1)']}
        )
        self.assertIn('`worker` exited (code 1)', said)

    def test_only_the_last_correction_asks_for_the_wall_by_name(self):
        judged = {'problems': [], 'end_details': [self.DOWN]}
        self.assertNotIn('blocked_by', verdict.complaint(judged))
        self.assertIn('blocked_by', verdict.complaint(judged, last=True))


class _Loop(_Harness):
    def _prompts(self):
        return self.sessions[0].prompts

    def _fixes(self):
        return [e['attempt'] for e in self.events if e['event'] == 'fix_applied']

    def _failed_once(self, script):
        """A run whose first result failed and whose corrections are spent."""
        conv = self._conv(script)
        self._start(conv)
        self.assertFalse(self._wait('done')['outcome']['verified'])
        self.assertEqual(len(self._prompts()), 1 + LIMIT)
        return conv


class StoppedAndStartedAgainTest(_Loop, unittest.TestCase):
    def test_the_agent_is_sent_the_check_that_failed_not_the_stop_it_undid(self):
        def script(s, prompt):
            if len(s.prompts) == 1:
                s.shell.call('run', {'argv': ['sleep', '30'], 'background': True, 'name': 'web'})
                s.shell.call('stop_service', {'name': 'web'})
                s.shell.call('run', {'argv': ['sleep', '30'], 'background': True, 'name': 'web'})
                return _result()
            return 'ok'

        conv = self._conv(script)
        self._start(conv)
        out = self._wait('done')['outcome']
        sent = self._prompts()[1]
        self.assertNotIn('stopped `web`', sent)
        self.assertIn(MISSING, sent)
        self.assertEqual(out['problems'], [])
        self.assertEqual([d['detail'] for d in out['end_details']], [MISSING])


class CorrectionsResumeTest(_Loop, unittest.TestCase):
    def _asks_then(self, later):
        def script(s, prompt):
            if len(s.prompts) == 1:
                s.shell.call('ask_user', {'question': 'Which port?', 'options': ['80', '81']})
                return _result()
            return later(s)

        conv = self._conv(script, hold_s=0.1)
        self._start(conv)
        waiting = self._wait('waiting')
        self.assertFalse(waiting['outcome']['verified'])
        self.assertEqual(len(self._prompts()), 1, 'corrected while a card was open')
        return conv, waiting['pending'][0]['id']

    def test_a_verdict_that_failed_behind_an_open_card_is_corrected_once_it_is_answered(self):
        def later(s):
            if len(s.prompts) == 2:
                return 'Thank you. The setup is complete and all services are running.'
            _ready(s)
            return _result()

        conv, card = self._asks_then(later)
        self.assertTrue(conv.answer(card, '80'))
        out = self._wait('done')['outcome']
        self.assertEqual(len(self._prompts()), 3)
        self.assertIn(MISSING, self._prompts()[2])
        self.assertTrue(out['verified'])

    def test_card_answers_share_one_correction_limit(self):
        conv, card = self._asks_then(lambda s: 'All services are running.')
        conv.answer(card, '80')
        out = self._wait('done')['outcome']
        self.assertEqual(self._fixes(), list(range(1, LIMIT + 1)))
        self.assertIn('blocked_by', self._prompts()[-1])
        self.assertFalse(out['verified'])

    def test_a_card_the_person_ignores_does_not_freeze_the_verdict(self):
        def later(s):
            if len(s.prompts) == 2:
                _ready(s)
                return 'Fixed it; everything is running now.'
            return _result()

        conv, _card = self._asks_then(later)
        conv.say('is it running?')
        self.assertTrue(self._wait('done')['outcome']['verified'])


class AQuestionIsNotSentBackTest(_Loop, unittest.TestCase):
    def test_a_question_it_only_answered_gets_the_check_again_and_no_correction(self):
        def script(s, prompt):
            return _result() if len(s.prompts) == 1 else 'It uses port 8000.'

        conv = self._failed_once(script)
        checks = len([e for e in self.events if e['event'] == 'end_check'])
        conv.say('which port does it use?')
        out = self._wait('done', 2)['outcome']
        self.assertEqual(len(self._prompts()), 2 + LIMIT)
        self.assertEqual(len(self._fixes()), LIMIT)
        self.assertEqual(len([e for e in self.events if e['event'] == 'end_check']), checks + 1)
        self.assertEqual([d['detail'] for d in out['end_details']], [MISSING])

    def test_a_question_that_started_nothing_does_not_wait_for_an_app_to_come_up(self):
        waits = []
        real = setup_agent._judge

        def spy(*a, **kw):
            waits.append(kw.get('wait_s'))
            return real(*a, **kw)

        def script(s, prompt):
            if 'which port' in prompt:
                s.shell.call('run', {'argv': ['true']})
                s.shell.call('write_file', {'path': 'zz-note.txt', 'content': 'x'})
            return _result() if len(s.prompts) == 1 else 'It uses port 8000.'

        with mock.patch.object(setup_agent, '_judge', side_effect=spy):
            conv = self._failed_once(script)
            del waits[:]
            conv.say('which port does it use?')
            self._wait('done', 2)
        self.assertTrue(waits)
        self.assertNotIn(None, waits)

    def test_leave_it_answered_in_words_is_not_sent_back(self):
        def script(s, prompt):
            return _result() if len(s.prompts) == 1 else 'Understood, leaving it as is.'

        conv = self._failed_once(script)
        conv.say("leave it, I'll fix it myself")
        self._wait('done', 2)
        self.assertEqual(len(self._prompts()), 2 + LIMIT)


class FinishIsBindingTest(_Loop, unittest.TestCase):
    def test_told_to_stop_trying_a_failing_result_is_not_sent_back(self):
        def script(s, prompt):
            return _result() if len(s.prompts) == 1 or 'told to finish' in prompt else 'ok'

        conv = self._failed_once(script)
        conv.say("that's enough, stop trying")
        out = self._wait('done', 2)['outcome']
        self.assertEqual(len(self._prompts()), 2 + LIMIT)
        self.assertEqual(len(self._fixes()), LIMIT)
        self.assertFalse(out['verified'])


class TheRunbookAsItNowStandsTest(_Loop, unittest.TestCase):
    def _fixed_in_prose(self, then):
        def script(s, prompt):
            n = len(s.prompts)
            if n <= 1 + LIMIT:
                return _result() if n == 1 else 'Still looking.'
            if n == 2 + LIMIT:
                _ready(s)
                return 'Fixed the missing variable; it is up now.'
            return then

        conv = self._failed_once(script)
        conv.say('try again')
        return self._wait('done', 2)['outcome']

    def test_a_fix_made_without_a_new_result_is_asked_for_its_runbook_and_judged_on_it(self):
        out = self._fixed_in_prose(_result().replace('steps', 'set ZZ_HOST first'))
        self.assertEqual(len(self._prompts()), 3 + LIMIT)
        self.assertIn('runbook as it now stands', self._prompts()[-1])
        self.assertTrue(out['verified'])
        self.assertIn('set ZZ_HOST first', out['runbook'])

    def test_with_no_new_runbook_given_it_is_partial_never_verified(self):
        out = self._fixed_in_prose('It is all up.')
        self.assertFalse(out['verified'])
        self.assertTrue(out['partial'])
        self.assertIn('written before the last fix', out['why_partial'])

    def test_a_result_that_said_what_blocks_it_is_left_alone(self):
        def script(s, prompt):
            if len(s.prompts) == 1:
                return '# Run it\n\n```setup-result\n{"blocked_by": "needs your VPN"}\n```'
            return 'It still needs your VPN.'

        conv = self._conv(script)
        self._start(conv)
        self._wait('done')
        conv.say('all done?')
        out = self._wait('done', 2)['outcome']
        self.assertEqual(len(self._prompts()), 3, 'the first answer, one challenge, the question')
        self.assertEqual(out['blocked_by'], 'needs your VPN')


class DownIsNotForeverTest(_Loop, unittest.TestCase):
    def test_an_app_that_went_down_and_came_back_is_verified_again(self):
        def script(s, prompt):
            if len(s.prompts) == 1:
                _ready(s)
                return _result()
            return 'It is up.'

        self._keep_open()
        conv = self._conv(script)
        self._start(conv)
        self.assertTrue(self._wait('done')['outcome']['verified'])
        ready = os.path.join(conv.shell.root, 'zz-ready.txt')
        os.remove(ready)
        conv.say('still up?')
        self.assertTrue(self._wait('done', 2)['outcome'].get('down_now'))
        conv.say('and now?')
        self.assertTrue(self._wait('done', 3)['outcome'].get('down_now'), 'still down')
        with open(ready, 'w') as fh:
            fh.write('up')
        conv.say('I restarted it, check again')
        out = self._wait('done', 4)['outcome']
        self.assertTrue(out['verified'])
        self.assertFalse(out.get('down_now'))
        self.assertEqual(len(self._prompts()), 4, 'nothing the agent did was sent back')

    def test_a_stop_report_stands_when_asked_about_and_gives_way_when_it_tries_again(self):
        def script(s, prompt):
            n = len(s.prompts)
            if n == 1:
                for _ in range(3):
                    s.shell.call('run', {'argv': ['false']})
                return 'It keeps failing.'
            if n == 4:
                _ready(s)
                return 'Fixed it.'
            return 'It failed three times.' if n == 3 else _result()

        conv = self._conv(script)
        self._start(conv)
        self.assertTrue(self._wait('done')['outcome']['stop_report'])
        conv.say('what happened?')
        self.assertTrue(self._wait('done', 2)['outcome']['stop_report'], 'asked, not retried')
        conv.say('try again')
        out = self._wait('done', 3)['outcome']
        self.assertTrue(out['verified'])
        self.assertFalse(out.get('stop_report'))


class ADeadPartIsFixedTest(_Loop, unittest.TestCase):
    def test_a_service_restarted_under_its_name_and_said_in_words_is_checked_again(self):
        def script(s, prompt):
            n = len(s.prompts)
            if n == 1:
                s.shell.call('run', {'argv': ['false'], 'background': True, 'name': 'worker'})
                _ready(s)
                return _result()
            if n == 2:
                s.shell.call('run', {'argv': ['sleep', '30'], 'background': True, 'name': 'worker'})
                return 'Restarted the worker; it is up now.'
            return _result()

        conv = self._conv(script)
        self._start(conv)
        out = self._wait('done')['outcome']
        self.assertTrue(out['verified'], out.get('why_partial'))
        self.assertEqual(self._fixes(), [1])

    def test_a_dead_entry_does_not_hold_it_partial_once_its_command_runs_under_a_new_name(self):
        tail = ['tail', '-f', 'zz-log.txt']  # exits 1 until the file exists, then stays up

        def script(s, prompt):
            if len(s.prompts) == 1:
                s.shell.call('run', {'argv': tail, 'background': True, 'name': 'worker'})
                _ready(s)
            else:
                s.shell.call('write_file', {'path': 'zz-log.txt', 'content': 'x'})
                s.shell.call('run', {'argv': tail, 'background': True, 'name': 'worker2'})
            return _result()

        conv = self._conv(script)
        self._start(conv)
        out = self._wait('done')['outcome']
        self.assertTrue(out['verified'], out.get('why_partial'))
        self.assertIn('`tail -f zz-log.txt` exited', self._prompts()[1])


class StopAndSecretsTest(_Loop, unittest.TestCase):
    def test_stop_pressed_during_a_correction_sends_nothing_more(self):
        def script(s, prompt):
            if len(s.prompts) > 1:
                conv.stop()
            return _result()

        conv = self._conv(script, autonomy='auto')
        self._start(conv)
        self._wait('stopped')
        time.sleep(0.5)
        self.assertEqual(len(self._prompts()), 2)

    def test_a_password_in_the_checked_url_never_reaches_the_reason(self):
        check = {
            'kind': 'http_ok',
            'url': 'http://admin:hunter2pass@127.0.0.1:9/',
            'contains': 'zz',
        }

        def script(s, prompt):
            return _result((check,)) if len(s.prompts) == 1 else 'ok'

        with mock.patch.object(predicates, 'WAIT_FOR_SERVICE_S', 0.0):
            conv = self._conv(script)
            self._start(conv)
            done = self._wait('done')
        why = done_frame(done['outcome'])['why_not_recorded']
        self.assertIn('127.0.0.1:9', why)
        self.assertNotIn('hunter2pass', why)
        self.assertNotIn('hunter2pass', json.dumps(self.events, default=str))
        self.assertNotIn('hunter2pass', conv.digest())


if __name__ == '__main__':
    unittest.main()
