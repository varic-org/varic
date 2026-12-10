"""Auto trusts the PROJECT's code, not code the AGENT wrote (R439). A script written or changed
during this setup is read line by line with the same classifier: one line that would ask makes
the whole script ask -- every time, Auto included -- on a card naming the script and that line.
A clean script runs as its commands would. A project's own tracked script runs as it always has.

VERDICT-ONLY: the shell runs over a `RecordingMachine`, so nothing here executes; tests assert
on the card and on what the shell TRIED to run. Payloads name relative canaries only.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_authored_scripts -v
"""

from __future__ import annotations

import os
import tempfile
import unittest

from setup_engine import shell as setup_shell
from setup_engine.home_harness import RecordingMachine, isolate_home
from setup_engine.inbox import Inbox
from setup_engine.tests.test_stop_and_consent import _repo

BAD = 'rm -rf zz-victim\n'


class _Case(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        self.root = tempfile.mkdtemp()
        self.events: list = []
        self.inbox = Inbox(self.events.append, hold_s=0)
        self.inbox.auto = True
        self.machine = RecordingMachine(self.root)
        self.shell = setup_shell.SetupShell(
            machine=self.machine, consent=self.inbox.consent, inbox=self.inbox
        )
        self.inbox.root = self.shell.root

    def write(self, rel, content):
        """A script setup made. Not through `write_file`, which refuses a new code file (R743):
        a command made it, so it is not the project's (`Originals`)."""
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(content)

    def run_(self, argv):
        return self.shell.call('run', {'argv': argv})

    def cards(self):
        return [e['ask'] for e in self.events if e['event'] == 'needs_you']

    def auto_ran(self):
        return [e for e in self.events if e['event'] == 'auto_allowed']


class AgentScriptTest(_Case):
    def test_the_repro_a_scratch_script_with_a_destructive_line_asks_in_auto(self):
        self.write(
            '.varic-scratch/test_login.sh',
            '#!/bin/bash\n# log in\ncurl -s http://localhost:8000/\n' + BAD,
        )
        _text, is_error = self.run_(['bash', '.varic-scratch/test_login.sh'])
        self.assertTrue(is_error)
        [card] = self.cards()
        self.assertEqual(card['key'], 'bash .varic-scratch/test_login.sh')
        self.assertIn('.varic-scratch/test_login.sh', card['question'])
        self.assertIn('rm -rf zz-victim', card['question'])
        self.assertEqual(card['recommended'], 'no')
        self.assertEqual(self.auto_ran(), [])
        self.assertEqual(self.machine.ran, [])

    def test_a_clean_script_runs_as_its_commands_would(self):
        self.write('hi.sh', 'echo hi\nls\n')
        _text, is_error = self.run_(['sh', 'hi.sh'])
        self.assertFalse(is_error)
        self.assertEqual(self.cards(), [])
        self.assertEqual(self.machine.ran, [['sh', 'hi.sh']])

    def test_dot_slash_and_a_nested_script_are_read_too(self):
        self.write('b.sh', BAD)
        self.write('a.sh', 'echo start\nbash b.sh\n')
        self.run_(['./a.sh'])
        [card] = self.cards()
        self.assertIn('rm -rf zz-victim', card['question'])
        self.assertEqual(self.machine.ran, [])

    def test_a_program_varic_cannot_read_line_by_line_asks_in_auto(self):
        self.write('seed.py', 'print("harmless")\n')
        self.run_(['python3', 'seed.py'])
        self.assertEqual(len(self.cards()), 1)
        self.assertEqual(self.auto_ran(), [])
        self.assertEqual(self.machine.ran, [])

    def test_a_script_too_large_to_read_asks(self):
        self.write('big.sh', 'echo hi\n' * 20000)
        self.run_(['bash', 'big.sh'])
        self.assertEqual(len(self.cards()), 1)
        self.assertEqual(self.machine.ran, [])

    def test_a_file_changed_during_setup_by_a_command_counts_as_written(self):
        with open(os.path.join(self.root, 'gen.sh'), 'w') as fh:
            fh.write(BAD)
        self.run_(['sh', 'gen.sh'])
        [card] = self.cards()
        self.assertIn('rm -rf zz-victim', card['question'])
        self.assertEqual(self.machine.ran, [])


class BuildOutputTest(_Case):
    """F5: the binary `go build -o server` wrote is the project's source compiled, not a
    script setup wrote, so Auto runs it without a card. A text file there still asks."""

    ELF = b'\x7fELF\x02\x01\x01\x00binary'

    def binary(self, rel, data=ELF):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as fh:
            fh.write(data)
        os.chmod(path, 0o755)

    def test_a_binary_a_build_named_runs_in_auto(self):
        for build, out, run in (
            (['go', 'build', '-o', 'server', '.'], 'server', './server'),
            (['go', 'build', './cmd/api'], 'api', './api'),
            (['cargo', 'build'], 'target/debug/app', './target/debug/app'),
        ):
            with self.subTest(build=build):
                self.run_(build)
                self.binary(out)
                _text, is_error = self.run_([run])
                self.assertFalse(is_error, _text)
                self.assertEqual(self.cards(), [])
                self.assertEqual(self.machine.ran[-1], [run])

    def test_a_script_at_the_build_output_still_asks(self):
        self.run_(['go', 'build', '-o', 'server', '.'])
        self.write('server', BAD)
        self.run_(['./server'])
        self.assertEqual(len(self.cards()), 1)

    def test_a_binary_no_build_named_still_asks(self):
        self.binary('server')
        self.run_(['./server'])
        self.assertEqual(len(self.cards()), 1)


class ProjectScriptTest(unittest.TestCase):
    def test_a_tracked_unmodified_project_script_is_project_code(self):
        isolate_home(self)
        with tempfile.TemporaryDirectory() as root:
            _repo(root, {'dev.sh': BAD})
            machine = RecordingMachine(root)
            shell = setup_shell.SetupShell(machine=machine, consent=lambda *a: self.fail('asked'))
            _text, is_error = shell.call('run', {'argv': ['bash', 'dev.sh']})
            self.assertFalse(is_error)
            self.assertEqual(machine.ran, [['bash', 'dev.sh']])


if __name__ == '__main__':
    unittest.main()
