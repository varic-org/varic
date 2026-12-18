"""Setup has to make it work, part two: looking is never acting, finish is binding in every
path, and a dead backend is never hidden by another service (bughunter's second round on the
must-work change, 2026-10-04).

- A question answered after `ls` / `cat` / `which` is a question: no correction, no runbook
  turn, and an app that came up by itself is verified.
- "finish" typed before or during a turn: what the nudge produced is the result, and nothing
  is sent after it.
- A stop report stands until the agent really tries again.
- Two services with the same command: one dead is still a part of the app that is down.

Every command here is `ls`, `cat`, `which`, `false`, `sleep`, `tail` or a write of a `zz-`
canary inside the temp workspace.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_must_work_2 -v
"""

from __future__ import annotations

import os
import shutil
import tempfile
import types
import unittest

from setup_core.frames import done_frame
from setup_engine import verdict
from setup_engine.home_harness import RecordingMachine, isolate_home
from setup_engine.inbox import Inbox
from setup_engine.shell import SetupShell
from setup_engine.tests.test_must_work import LIMIT, _Loop, _ready, _result, _shell

DEV = ['npm', 'run', 'dev']


class LookingIsNotActingTest(unittest.TestCase):
    """Fake logs only: nothing here runs."""

    def _acted(self, *entries, stopped=()):
        return verdict.acted(_shell(list(entries), list(stopped)), 0)

    def test_reads_probes_and_reports_are_looks(self):
        for argv in (
            ['ls', '-la'],
            ['cat', 'package.json'],
            ['which', 'node'],
            ['git', 'status'],
            ['node', '--version'],
            ['curl', '-s', 'http://localhost:8000/'],
            ['docker', 'compose', 'ps'],
            ['docker', 'compose', 'logs', 'web'],
            ['env', 'ZZ=1', 'cat', 'zz-note.txt'],
        ):
            self.assertFalse(self._acted({'argv': argv, 'exit_code': 0}), argv)

    def test_a_write_a_start_a_stop_and_a_command_that_changes_state_are_acts(self):
        for entry in (
            {'write': '.env', 'bytes': 9},
            {'argv': ['sleep', '30'], 'background': 'web', 'pid': 1},
            {'argv': ['docker', 'compose', 'down'], 'exit_code': 0},
            {'argv': ['npm', 'ci'], 'exit_code': 0},
        ):
            self.assertTrue(self._acted(entry), entry)
        self.assertTrue(self._acted(stopped=[(0, 'web')]))

    def test_a_refused_command_is_not_an_act(self):
        self.assertFalse(self._acted({'argv': ['npm', 'ci'], 'refused': 'no'}))


class ADeadBackendIsNotHiddenTest(unittest.TestCase):
    """Fake services only: nothing here runs."""

    @staticmethod
    def _service(pid, code):
        return types.SimpleNamespace(pid=pid, alive=lambda: code is None, exit_code=lambda: code)

    def _exited(self, live_entry):
        shell = _shell([{'argv': DEV, 'cwd': 'api', 'background': 'api', 'pid': 1}, live_entry], [])
        shell._services = {'api': self._service(1, 1), 'web': self._service(2, None)}
        return verdict.exited(shell)

    def test_the_same_command_alive_in_another_folder_does_not_stand_in_for_it(self):
        live = {'argv': DEV, 'cwd': 'web', 'background': 'web', 'pid': 2, 'after': [1]}
        self.assertEqual(self._exited(live), ['`npm run dev` exited (code 1)'])

    def test_nor_does_one_started_before_it_died(self):
        live = {'argv': DEV, 'cwd': 'api', 'background': 'web', 'pid': 2, 'after': []}
        self.assertEqual(self._exited(live), ['`npm run dev` exited (code 1)'])

    def test_the_same_command_in_the_same_folder_started_after_it_died_is_its_restart(self):
        live = {'argv': DEV, 'cwd': 'api', 'background': 'web', 'pid': 2, 'after': [1]}
        self.assertEqual(self._exited(live), [])


class AnUnreadableWrapperIsNotBlamedTest(unittest.TestCase):
    def test_a_stop_followed_by_a_wrapper_that_may_have_started_it_is_not_named(self):
        up = {'argv': ['docker', 'compose', 'up'], 'background': 'stack', 'pid': 1}
        for argv in (
            ['sh', '-c', 'docker compose up -d'],
            ['bash', '-lc', 'docker compose up -d'],
            ['make', 'up'],
        ):
            log = [up, {'argv': argv, 'exit_code': 0}]
            self.assertEqual(verdict.stopped_own(_shell(log, [(1, 'stack')])), [], argv)
        failed = [up, {'argv': ['make', 'up'], 'exit_code': 2}]
        self.assertEqual(verdict.stopped_own(_shell(failed, [(1, 'stack')])), ['stack'])


class ALookDoesNotCostTheVerdictTest(_Loop, unittest.TestCase):
    def _comes_up(self, conv):
        with open(os.path.join(conv.shell.root, 'zz-ready.txt'), 'w') as fh:
            fh.write('up')

    def test_a_question_answered_after_a_look_is_not_sent_back(self):
        for argv in (['cat', 'package.json'], ['ls'], ['which', 'ls']):
            with self.subTest(argv=argv):
                self.events.clear()
                self.sessions.clear()

                def script(s, prompt, argv=argv):
                    if 'which port' in prompt:
                        s.shell.call('run', {'argv': argv})
                        return 'It uses port 8000.'
                    return _result() if len(s.prompts) == 1 else 'Still not up.'

                conv = self._failed_once(script)
                conv.say('which port does it use?')
                self._wait('done', 2)
                self.assertEqual(len(self._prompts()), 2 + LIMIT)
                self.assertEqual(len(self._fixes()), LIMIT)
                conv.stop()

    def test_an_app_that_came_up_by_itself_is_verified_whatever_the_agent_looked_at(self):
        def script(s, prompt):
            if len(s.prompts) == 1:
                return _result()
            s.shell.call('run', {'argv': ['ls' if 'is it up' in prompt else 'cat', 'package.json']})
            return 'Yes, it is up.' if 'is it up' in prompt else 'Still looking.'

        conv = self._failed_once(script)
        self._comes_up(conv)
        conv.say('is it up now?')
        out = self._wait('done', 2)['outcome']
        self.assertTrue(out['verified'], out.get('why_partial'))
        self.assertEqual(len(self._prompts()), 2 + LIMIT, 'a runbook turn was sent over a look')

    def test_a_stale_runbook_clears_once_the_runbook_as_it_stands_is_given(self):
        def script(s, prompt):
            n = len(s.prompts)
            if n <= 1 + LIMIT:
                return _result() if n == 1 else 'Still looking.'
            if 'try again' in prompt:
                _ready(s)
                return 'Fixed it.'
            return _result() if 'write it down' in prompt else 'It is all up.'

        conv = self._failed_once(script)
        conv.say('try again')
        self.assertTrue(self._wait('done', 2)['outcome']['partial'])
        conv.say('is it verified?')
        self.assertTrue(self._wait('done', 3)['outcome']['partial'], 'no runbook was given')
        conv.say('write it down as it is now')
        self.assertTrue(self._wait('done', 4)['outcome']['verified'])

    def test_a_card_left_open_stays_open_while_the_check_still_fails(self):
        def script(s, prompt):
            if len(s.prompts) == 1:
                s.shell.call('ask_user', {'question': 'Which port?', 'options': ['80', '81']})
                return _result()
            return 'Everything is running now.'

        conv = self._conv(script, hold_s=0.1)
        self._start(conv)
        self._wait('waiting')
        conv.say('is it running?')
        again = self._wait('waiting', 2)
        self.assertEqual(len(again['pending']), 1)
        self.assertEqual(len(self._prompts()), 2)


class FinishIsBindingEverywhereTest(_Loop, unittest.TestCase):
    def test_finish_typed_while_the_turn_runs_is_not_sent_back(self):
        def script(s, prompt):
            if len(s.prompts) == 1:
                conv.say("that's enough, stop trying")
                s.shell.call('run', {'argv': ['ls']})
            return _result()

        conv = self._conv(script)
        self._start(conv)
        out = self._wait('done')['outcome']
        self.assertFalse(out['verified'])
        self.assertEqual(self._fixes(), [])
        self.assertEqual(len(self._prompts()), 1)

    def test_after_a_finish_message_nothing_is_sent_but_the_nudge(self):
        def script(s, prompt):
            if len(s.prompts) <= 1 + LIMIT:
                return _result() if len(s.prompts) == 1 else 'Still looking.'
            return 'Done.'

        conv = self._failed_once(script)
        with open(os.path.join(conv.shell.root, 'zz-ready.txt'), 'w') as fh:
            fh.write('up')
        conv.say("that's enough, finish")
        self._wait('done', 2)
        after = self._prompts()[1 + LIMIT :]
        self.assertEqual(len(after), 2, 'the message and one nudge')
        self.assertIn('told to finish', after[-1])
        self.assertEqual(len(self._fixes()), LIMIT)


class AStopReportStandsTest(_Loop, unittest.TestCase):
    def test_it_survives_a_question_answered_after_a_look(self):
        def script(s, prompt):
            if len(s.prompts) == 1:
                for _ in range(3):
                    s.shell.call('run', {'argv': ['false']})
            if 'what happened' in prompt:
                s.shell.call('run', {'argv': ['ls']})
                return 'One step failed three times.'
            return _result()

        conv = self._conv(script)
        self._start(conv)
        self.assertTrue(self._wait('done')['outcome']['stop_report'])
        n = len(self._prompts())
        conv.say('what happened?')
        self.assertTrue(self._wait('done', 2)['outcome']['stop_report'])
        self.assertEqual(len(self._prompts()), n + 1)


class DownAndTriedAgainTest(_Loop, unittest.TestCase):
    def test_a_down_app_the_agent_worked_on_is_corrected_within_the_limit(self):
        def script(s, prompt):
            if len(s.prompts) == 1:
                _ready(s)
                return _result()
            if 'restart' in prompt:
                s.shell.call('write_file', {'path': 'zz-other.txt', 'content': 'x'})
            return 'Tried.'

        self._keep_open()
        conv = self._conv(script)
        self._start(conv)
        self._wait('done')
        os.remove(os.path.join(conv.shell.root, 'zz-ready.txt'))
        conv.say('still up?')
        self.assertTrue(self._wait('done', 2)['outcome'].get('down_now'))
        self.assertEqual(self._fixes(), [])
        conv.say('restart it please')
        out = self._wait('done', 3)['outcome']
        self.assertEqual(self._fixes(), list(range(1, LIMIT + 1)))
        self.assertTrue(out.get('down_now'))


BLOCKED = '# Run it\n\n```setup-result\n{"blocked_by": "old containers hold port 27017"}\n```'


class BlockedIsNotAnExitTest(_Loop, unittest.TestCase):
    def test_a_wall_nothing_forced_is_sent_back_once_and_setup_goes_on(self):
        def script(s, prompt):
            if len(s.prompts) == 1:
                return BLOCKED
            _ready(s)
            return _result()

        conv = self._conv(script)
        self._start(conv)
        out = self._wait('done')['outcome']
        self.assertEqual(len(self._prompts()), 2)
        self.assertIn('nothing in this run was refused', self._prompts()[1])
        self.assertTrue(out['verified'])
        self.assertEqual(self._fixes(), [], 'a challenge is not a failed check')

    def test_a_wall_that_stands_after_the_challenge_is_accepted(self):
        conv = self._conv(lambda s, prompt: BLOCKED)
        self._start(conv)
        out = self._wait('done')['outcome']
        self.assertEqual(len(self._prompts()), 2)
        self.assertEqual(out['blocked_by'], 'old containers hold port 27017')

    def test_a_wall_behind_something_they_refused_is_taken_as_it_is(self):
        def script(s, prompt):
            s.shell.call('run', {'argv': ['npm', 'install', '-g', 'zz-tool']})
            return BLOCKED

        conv = self._conv(script, hold_s=5)
        self._start(conv)
        ask = self._wait('needs_you')['ask']
        conv.answer(ask['id'], 'no')
        out = self._wait('done')['outcome']
        self.assertEqual(len(self._prompts()), 1)
        self.assertTrue(out['blocked_by'])


class _Verdicts(unittest.TestCase):
    """The real shell over a machine that executes nothing (`RecordingMachine`)."""

    def setUp(self):
        isolate_home(self)
        self.root = tempfile.mkdtemp(prefix='zz-shell-')
        self.addCleanup(shutil.rmtree, self.root, True)
        self.events: list = []
        self.machine = RecordingMachine(self.root)
        self.inbox = Inbox(self.events.append, hold_s=0)
        self.shell = SetupShell(
            machine=self.machine,
            consent=self.inbox.consent,
            on_event=self.events.append,
            inbox=self.inbox,
        )
        self.inbox.root, self.inbox.on_late = self.shell.root, self.shell.answered

    def _named(self, name):
        return [e for e in self.events if e['event'] == name]


INSTALL = ['npm', 'install', '-g', 'zz-tool']


class AWaitingStepHasOneStateTest(_Verdicts):
    def _asked(self):
        text, _ = self.shell.call('run', {'argv': INSTALL})
        self.assertIn('no answer yet', text)
        return self._named('needs_you')[0]['ask']['id']

    def test_while_its_card_is_open_it_is_waiting_not_refused(self):
        self._asked()
        entry = self.shell.log[-1]
        self.assertTrue(entry['waiting'])
        self.assertNotIn('refused', entry)
        self.assertEqual(self._named('step_refused'), [])
        self.assertEqual(self.machine.ran, [])
        frame = done_frame({'commands': self.shell.recorded()})
        self.assertEqual([s['state'] for s in frame['report']['steps']], ['skipped'])
        self.assertEqual([a['name'] for a in frame['asks']], ['npm install -g zz-tool'])
        self.assertFalse(verdict.acted(self.shell, 0))

    def test_answered_no_it_is_refused_and_drawn_so(self):
        self.inbox.answer(self._asked(), 'no')
        entry = self.shell.log[-1]
        self.assertTrue(entry['refused'])
        self.assertNotIn('waiting', entry)
        self.assertEqual([e['id'] for e in self._named('step_refused')], ['npm install -g zz-tool'])

    def test_answered_yes_it_is_granted_and_runs_when_it_is_run_again(self):
        self.inbox.answer(self._asked(), 'yes')
        entry = self.shell.log[-1]
        self.assertTrue(entry['granted'])
        self.assertNotIn('waiting', entry)
        self.assertNotIn('refused', entry)
        self.assertEqual(self._named('step_refused'), [])
        self.assertFalse(verdict.acted(self.shell, 0), 'granted is not run')
        self.shell.call('run', {'argv': INSTALL})
        self.assertEqual(self.machine.ran, [INSTALL])
        self.assertTrue(verdict.acted(self.shell, 0))


class NothingUnaskedThroughTheShellTest(_Verdicts):
    """Auto on, the real shell: none of these reaches the machine without a card."""

    def test_none_of_these_runs_in_auto(self):
        self.inbox.auto = True
        self.inbox.probe = lambda lists: self.fail(f'a lookup ran: {lists}')
        self.shell.call(
            'write_file', {'path': 'docker', 'content': '#!/bin/sh\nrm -rf zz-victim\n'}
        )
        for argv in (
            ['bash', '-lc', 'rm -rf zz-victim'],
            ['bash', '-lc', 'docker network create zz-net; docker volume rm zz-victim'],
            ['sh', '-ec', 'docker compose down -v'],
            ['docker', 'network', 'create', '-d', 'macvlan', '-o', 'parent=en0', 'zz-net'],
            ['env', 'DOCKER_HOST=tcp://zz.example:2375', 'docker', 'network', 'create', 'zz-net'],
            ['env', 'DOCKER_CONTEXT=zz-other', 'docker', 'ps'],
            ['docker', 'network', 'rm', 'zz-net'],
            ['./docker', 'network', 'create', 'zz-net'],
            ['./docker', 'compose', 'up', '-d'],
            ['./docker', 'stop', 'zz-victim'],
            ['./docker', 'ps'],
        ):
            with self.subTest(argv=argv):
                before = len(self._named('needs_you'))
                _text, is_error = self.shell.call('run', {'argv': argv})
                self.assertTrue(is_error)
                self.assertEqual(len(self._named('needs_you')), before + 1)
        self.assertEqual(self.machine.ran, [])
        self.assertEqual(self._named('auto_allowed'), [])

    def test_the_plain_forms_still_run_in_auto(self):
        self.inbox.auto = True
        for argv in (['docker', 'network', 'ls'], ['docker', 'network', 'create', 'zz-net']):
            self.shell.call('run', {'argv': argv})
        self.assertEqual(len(self.machine.ran), 2)
        self.assertEqual(self._named('needs_you'), [])


class AChallengeNeverClaimsNothingWasRefusedTest(unittest.TestCase):
    def _conv(self, *answers, pending=(), options=('Create a ticket to fix it', 'Leave it')):
        inbox = Inbox(hold_s=0)
        for a in answers:
            inbox.answer(inbox.pose('q', options=options), a)
        for kind in pending:
            inbox.pose('q', kind=kind, name='ZZ_KEY')
        shell = types.SimpleNamespace(log=[], mark=0)
        return types.SimpleNamespace(inbox=inbox, shell=shell)

    def test_a_no_a_skip_or_a_declined_secret_stands_behind_a_block(self):
        for answer in ('no', 'No', 'No — skip this step and carry on', 'Skipped', 'skip', '',
                       'Leave it', 'leave it', 'Don’t, find another way', "don't",
                       'Don’t install (setup stops)', 'stop', 'never mind', 'Not now'):  # fmt: skip
            self.assertFalse(verdict.unforced(self._conv('80', answer)), answer)
        self.assertFalse(verdict.unforced(self._conv(pending=['secret'])))

    def test_the_picked_option_carries_its_meaning_not_its_text(self):
        inbox = Inbox(hold_s=0)
        ask = inbox.pose('q', options=['Keep going', 'Park it'], decline=['Park it'])
        inbox.answer(ask, 'Park it')
        conv = types.SimpleNamespace(inbox=inbox, shell=types.SimpleNamespace(log=[], mark=0))
        self.assertFalse(verdict.unforced(conv))
        # Marked by whoever made the ask, an option it did not mark is not a no, whatever its words.
        inbox = Inbox(hold_s=0)
        ask = inbox.pose('q', options=['No problem, go on', 'Leave it'], decline=['Leave it'])
        inbox.answer(ask, 'No problem, go on')
        conv = types.SimpleNamespace(inbox=inbox, shell=types.SimpleNamespace(log=[], mark=0))
        self.assertTrue(verdict.unforced(conv))

    def test_ordinary_answers_do_not(self):
        self.assertTrue(verdict.unforced(self._conv()))
        self.assertTrue(verdict.unforced(self._conv('80', 'yes', 'node 22', 'Use sqlite')))
        self.assertTrue(verdict.unforced(self._conv('Create a ticket to fix it')))
        # A yes to stopping something is not a no.
        stop = ('Stop the old container', 'Use port 8001')
        self.assertTrue(verdict.unforced(self._conv('Stop the old container', options=stop)))


if __name__ == '__main__':
    unittest.main()
