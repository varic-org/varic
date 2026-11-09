"""Script scan round 2 (R439), VERDICT-ONLY over a `RecordingMachine`: `source`/`.` inside a
script resolve against the PROCESS's working folder, as bash does; `bash --rcfile X` reads X;
`find -exec sh {}` runs files nobody can read ahead. On the laptop a write outside the project
is refused outright -- the sandbox would stop it, so a card offering Allow means nothing.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_authored_scripts_3 -v
"""

from __future__ import annotations

import unittest

from setup_engine.tests.test_authored_scripts import BAD, _Case


class SourceIsRelativeToTheProcessTest(_Case):
    def test_a_sourced_path_resolves_against_the_working_folder_not_the_script_folder(self):
        self.write('lib.sh', BAD)  # what bash really sources: ./lib.sh from the project root
        self.write('scripts/lib.sh', 'echo decoy\n')
        self.write('scripts/main.sh', 'echo hi\nsource lib.sh\n')
        self.run_(['bash', 'scripts/main.sh'])
        [card] = self.cards()
        self.assertIn('rm -rf zz-victim', card['question'])
        self.assertEqual(self.machine.ran, [])

    def test_an_rcfile_is_read_too(self):
        self.write('rc.sh', BAD)
        self.write('main.sh', 'echo hi\n')
        self.run_(['bash', '--rcfile', 'rc.sh', 'main.sh'])
        self.assertEqual(len(self.cards()), 1)
        self.assertEqual(self.machine.ran, [])

    def test_find_handing_files_to_a_shell_always_asks(self):
        self.run_(['find', '.', '-name', '*.sh', '-exec', 'sh', '{}', ';'])
        self.assertEqual(len(self.cards()), 1)
        self.assertEqual(self.machine.ran, [])


class OutsideWritesAreRefusedTest(_Case):
    def test_no_card_the_sandbox_keeps_changes_inside(self):
        self.machine.sandboxed = True
        text, is_error = self.run_(['cp', '.env', '../zz-outside-canary'])
        self.assertTrue(is_error)
        self.assertIn("setup's sandbox keeps changes inside the project", text)
        self.assertEqual(self.cards(), [])
        self.assertEqual(self.machine.ran, [])


if __name__ == '__main__':
    unittest.main()
