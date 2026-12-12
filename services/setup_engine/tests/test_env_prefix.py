"""A command with a one-time environment prefix (2026-12-10): pip filled the cage's 1 GB temp
folder, the agent ran `env TMPDIR=<project>/.tmp pip install`, and varic refused it outright
as if it would SAVE the variable -- setup ended "blocked". Now it is a card, every time: what is
set, for this one command, nothing saved. Auto (2026-12-12) runs the recommended-yes ones
(a temp folder, HOME) without a card and still asks for the rest. Saving such a name stays
refused (`test_secrets`).

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_env_prefix -v
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest

from setup_engine import shell_checks
from setup_engine.home_harness import isolate_home
from setup_engine.inbox import Inbox
from setup_engine.shell import SetupShell


class CardTest(unittest.TestCase):
    def test_a_temp_folder_for_one_command_is_recommended_yes(self):
        card, rec = shell_checks.env_question(
            ['env', 'TMPDIR=/work/app/.tmp', 'pip', 'install', '--cache-dir=/x', '-r', 'r.txt']
        )
        self.assertEqual(rec, 'yes')
        self.assertIn('`pip install --cache-dir=/x -r r.txt`', card)
        self.assertIn('`TMPDIR` changed for this one command', card)
        self.assertIn('Nothing is saved', card)

    def test_a_preload_is_asked_but_recommended_no(self):
        card, rec = shell_checks.env_question(['env', 'LD_PRELOAD=./x.so', 'node', 'a.js'])
        self.assertEqual(rec, 'no')
        self.assertIn('`LD_PRELOAD`', card)

    def test_a_plain_variable_needs_no_card(self):
        self.assertEqual(shell_checks.unsafe_env(['env', 'PORT=3000', 'npm', 'start']), '')


class RunTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.asked = []

    def _shell(self, answer):
        inbox = Inbox(lambda e: None)

        def consent(argv, verdict, reason):
            sticky = inbox.sticky.get(' '.join(argv))
            self.asked.append((sticky, reason))
            return answer

        return SetupShell(self.root, consent=consent, inbox=inbox)

    def test_a_yes_runs_it_with_the_variable_set(self):
        tmp = os.path.join(self.root, '.varic-scratch', 'tmp')
        os.makedirs(tmp)
        text, is_error = self._shell(True).call(
            'run', {'argv': ['printenv', 'TMPDIR'], 'env': {'TMPDIR': tmp}}
        )
        self.assertFalse(is_error, text)
        self.assertIn(tmp, text)
        (card, rec), reason = self.asked[0]
        self.assertEqual(rec, 'yes')
        self.assertIn('for this one command', reason)

    def test_a_no_does_not_run_it(self):
        text, is_error = self._shell(False).call(
            'run', {'argv': ['env', 'TMPDIR=/elsewhere', 'printenv', 'TMPDIR']}
        )
        self.assertTrue(is_error)
        self.assertNotIn('/elsewhere\\n', text)

    def test_a_name_that_is_no_variable_is_refused_without_a_card(self):
        text, is_error = self._shell(True).call(
            'run', {'argv': ['env', '1BAD=x', 'printenv', 'PORT']}
        )
        self.assertTrue(is_error)
        self.assertIn('not an environment variable name', text)
        self.assertEqual(self.asked, [])


class AutoTest(unittest.TestCase):
    """Auto through the real `Inbox.consent`: a recommended-yes card never reaches a person."""

    def setUp(self):
        isolate_home(self)
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.events = []
        self.inbox = Inbox(self.events.append)
        self.inbox.auto = True
        self.inbox.ask = self._ask
        self.asked = []
        self.shell = SetupShell(self.root, consent=self.inbox.consent, inbox=self.inbox)

    def _ask(self, question, **kw):
        self.asked.append((question, kw.get('recommended')))
        return 'no'

    def test_a_temp_folder_and_home_run_without_a_card(self):
        tmp = os.path.join(self.root, '.varic-scratch', 'tmp')
        os.makedirs(tmp)
        text, is_error = self.shell.call(
            'run', {'argv': ['printenv', 'TMPDIR'], 'env': {'TMPDIR': tmp, 'HOME': self.root}}
        )
        self.assertFalse(is_error, text)
        self.assertIn(tmp, text)
        self.assertEqual(self.asked, [])
        self.assertEqual(self.inbox.sticky, {})
        self.assertIn('auto_allowed', [e.get('event') for e in self.events])

    def test_a_preload_is_still_asked_in_auto(self):
        text, is_error = self.shell.call(
            'run', {'argv': ['env', 'LD_PRELOAD=./x.so', 'printenv', 'PORT']}
        )
        self.assertTrue(is_error)
        self.assertEqual(len(self.asked), 1)
        question, rec = self.asked[0]
        self.assertIn('`LD_PRELOAD`', question)
        self.assertEqual(rec, 'no')


if __name__ == '__main__':
    unittest.main()
