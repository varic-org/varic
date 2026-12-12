"""The laptop setup loop, as the fourth real local run (2026-09-29, "Run 4") broke it.

- Skip on a permission card is a no, and a no is final: the agent re-asked "Should I proceed
  with installing serve globally?" as a free-text question, Yes recommended (R4-N2).
- What Varic tells the agent about the person's words never names them in the third person:
  the thread read "The person told me to run `npm run build`" (R4-N6).

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_run4_loop -v
"""

from __future__ import annotations

import re
import threading
import time
import unittest

from setup_core import transcript as tx
from setup_engine import verdict
from setup_engine.agent_prompt import task_prompt
from setup_engine.home_harness import isolate_home
from setup_engine.inbox import Inbox
from setup_engine.tests.test_conversation import _Harness

_GLOBAL = ['npm', 'install', '-g', 'serve']


def _refused(inbox: Inbox, argv=_GLOBAL) -> None:
    """The person pressed Skip on the permission card for `argv` (Skip posts "no")."""
    got = []
    t = threading.Thread(target=lambda: got.append(inbox.consent(argv, 'ask', 'machine-wide')))
    t.start()
    for _ in range(100):
        if inbox.pending():
            break
        time.sleep(0.02)
    inbox.answer(inbox.pending()[0]['id'], 'no')
    t.join(5)


class ARefusedCommandIsNotReAskedAsAQuestion(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_ask_user_about_the_refused_command_puts_no_card_up(self):
        asks = []
        inbox = Inbox(lambda ev: asks.append(ev) if ev['event'] == 'needs_you' else None, hold_s=5)
        _refused(inbox)
        text, is_error = inbox.ask_tool(
            {
                'question': 'Should I proceed with installing serve globally?',
                'options': ['Yes', 'No'],
                'recommended': 'Yes',
            }
        )
        self.assertEqual(len(asks), 1, 'the refused command was put to them again')
        self.assertTrue(is_error)
        self.assertIn('npm install -g serve', text)

    def test_an_unrelated_question_is_still_asked(self):
        inbox = Inbox(hold_s=0.05)
        _refused(inbox)
        inbox.ask_tool({'question': 'Which port should the preview use?', 'options': ['4181']})
        self.assertEqual(
            [a['question'] for a in inbox.pending()][-1:], ['Which port should the preview use?']
        )


class AProseQuestionAboutARefusedCommandIsNotACard(_Harness, unittest.TestCase):
    def test_the_turn_ending_on_it_leaves_no_card(self):
        def script(s, prompt):
            if len(s.prompts) > 1:
                return 'ok'
            s.shell.call('run', {'argv': _GLOBAL})
            return 'I could not install it. Should I proceed with installing serve globally?'

        conv = self._conv(script, hold_s=0.2)
        self._start(conv)
        for _ in range(100):
            if conv.inbox.pending():
                break
            time.sleep(0.02)
        conv.answer(conv.inbox.pending()[0]['id'], 'no')
        self._wait('done')
        self.assertEqual(conv.inbox.pending(), [])


class APlaceholderDatabaseTouchesNoDatabase(unittest.TestCase):
    """ "Skip it with a placeholder" was followed by "Create a database user 'conduit' and
    database 'conduit_dev' in PostgreSQL" in the owner's own Postgres, Allow recommended (R4-N3)."""

    def setUp(self):
        isolate_home(self)
        self.asks = []
        self.inbox = Inbox(
            lambda ev: self.asks.append(ev) if ev['event'] == 'needs_you' else None, hold_s=0.05
        )
        ask = self.inbox.pose(
            'This project needs Postgres. How should setup get one?',
            options=[
                'Use the Postgres already running on this Mac',
                'Use a connection string I give you',
                "Skip it with a placeholder (features using it won't work)",
            ],
        )
        self.inbox.answer(ask, "Skip it with a placeholder (features using it won't work)")

    def test_no_database_question_after(self):
        text, is_error = self.inbox.ask_tool(
            {
                'question': "Create a database user 'conduit' and database 'conduit_dev' in PostgreSQL?"
            }
        )
        self.assertEqual(len(self.asks), 1)
        self.assertTrue(is_error)
        self.assertIn('placeholder', text)

    def test_no_database_command_after(self):
        self.assertFalse(self.inbox.consent(['createuser', 'conduit'], 'ask', 'machine-wide'))
        self.assertFalse(self.inbox.consent(['psql', '-c', 'select 1'], 'ask', 'machine-wide'))
        self.assertEqual(len(self.asks), 1)

    def test_the_agent_is_told_what_the_placeholder_means(self):
        said = self.inbox.take()
        self.assertIn('no database', said)


class AWriteIsRecordedWhereATeammateFindsIt(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_an_absolute_path_in_the_workspace_is_recorded_relative(self):
        # Run 4: setup.json recorded `/var/folders/.../varic-setup-0mfu3ep4/.env`.
        import os
        import shutil
        import tempfile

        from setup_engine.shell import SetupShell

        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        shell = SetupShell(root)
        shell.call('write_file', {'path': os.path.join(root, '.env'), 'content': 'PORT=1\n'})
        self.assertEqual(shell.log[-1]['write'], '.env')


class ACommandCanCarryAnEnvironmentVariable(unittest.TestCase):
    """Run 4: "I can't pass environment variables with the tool constraints" became a question
    for a plain `PORT=3123 npm run start` (R4-N7)."""

    def setUp(self):
        isolate_home(self)
        import shutil
        import tempfile

        from setup_engine.shell import SetupShell

        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        self.shell = SetupShell(root)

    def test_env_reaches_the_command_and_the_record_says_how(self):
        text, is_error = self.shell.call(
            'run', {'argv': ['printenv', 'PORT'], 'env': {'PORT': '3123'}}
        )
        self.assertFalse(is_error, text)
        self.assertIn('3123', text)
        self.assertEqual(self.shell.log[-1]['argv'], ['env', 'PORT=3123', 'printenv', 'PORT'])

    def test_a_variable_that_changes_what_runs_needs_a_yes(self):
        # Asked about, never refused unasked (`test_env_prefix`); with nobody to say yes, it
        # does not run.
        for args in (
            {'argv': ['printenv', 'PORT'], 'env': {'NODE_OPTIONS': '--require ./x.js'}},
            {'argv': ['env', 'LD_PRELOAD=./x.so', 'printenv', 'PORT']},
        ):
            text, is_error = self.shell.call('run', args)
            self.assertTrue(is_error)
            self.assertIn('without a yes', text)
            self.assertNotIn('exit_code', self.shell.log[-1])


class AServerTheRunEndedIsMarked(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_a_stopped_or_dead_server_is_marked_ended_in_the_record(self):
        import shutil
        import tempfile

        from setup_engine.shell import SetupShell

        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        shell = SetupShell(root)
        self.addCleanup(shell.close)
        shell.call('run', {'argv': ['sleep', '30'], 'background': True, 'name': 'dev'})
        shell.call('stop_service', {'name': 'dev'})
        shell.call('run', {'argv': ['true'], 'background': True, 'name': 'once'})
        shell.call('run', {'argv': ['sleep', '30'], 'background': True, 'name': 'web'})
        ended = {e['background']: e.get('ended', False) for e in shell.recorded()}
        self.assertEqual(ended, {'dev': True, 'once': True, 'web': False})


_PERSON = re.compile(r'\bperson\b', re.IGNORECASE)


class WhatTheAgentIsToldNeverSaysThePerson(unittest.TestCase):
    """The agent mirrors the words it is handed: a relay that says "The person said" comes back
    as "The person told me" in a thread the person reads."""

    def setUp(self):
        isolate_home(self)

    def test_every_relay(self):
        inbox = Inbox(hold_s=0.05)
        q = inbox.pose('Port?', options=['5174'])
        p = inbox.pose('Let setup run?', kind='permission', name='npm i -g x')
        s = inbox.pose('Key?', kind='secret', name='API_KEY')
        inbox.answer(q, '5174')
        inbox.answer(p, 'no')
        inbox.answer(s, tx.SAVED)
        inbox.say('use port 4181')
        relays = [inbox.drain(), inbox.ask_tool({'question': 'Port again?'})[0]]
        history = [
            {'kind': 'you', 'text': 'use sqlite'},
            {'kind': 'ask', 'ask': {'id': 'a', 'kind': 'question', 'question': 'Port?'}},
            {'kind': 'ask', 'ask': {'id': 'b', 'kind': 'permission', 'name': 'npm i -g x'}},
            {'kind': 'answered', 'id': 'a', 'value': '5174'},
        ]
        relays += [
            tx.answer_message(history, 'a', '5174'),
            tx.answer_message(history, 'b', 'no'),
            tx.answer_message(history, 'zzz', 'yes'),
            tx.secret_message('API_KEY', tx.SAVED),
            tx.secret_message('API_KEY', 'skip'),
            tx.digest(history),
            verdict.FINISH_NUDGE,
            task_prompt('/w', contained=False, note='run it on port 3123'),
        ]
        for text in relays:
            self.assertIsNone(_PERSON.search(text), text)


if __name__ == '__main__':
    unittest.main()
