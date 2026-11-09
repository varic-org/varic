"""Every road to a script the agent wrote is followed -- launchers, shell flags, `source` -- while
what a package manager installed stays the project's, and the card names the script from the
project root (R439).

VERDICT-ONLY over a `RecordingMachine`: nothing executes. Payloads are relative canaries.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_authored_scripts_2 -v
"""

from __future__ import annotations

import os
import unittest

from setup_engine.tests.test_authored_scripts import BAD, _Case


class LaunchersAndFlagsTest(_Case):
    def test_every_road_to_the_script_reads_it(self):
        self.write('x.sh', BAD)
        for argv in (
            ['env', '-i', 'FOO=1', 'bash', 'x.sh'],
            ['nohup', 'bash', 'x.sh'],
            ['nice', 'sh', 'x.sh'],
            ['timeout', '30', 'bash', 'x.sh'],
            ['time', 'bash', 'x.sh'],
            ['stdbuf', '-oL', 'bash', 'x.sh'],
            ['command', 'bash', 'x.sh'],
            ['bash', '-o', 'pipefail', 'x.sh'],
            ['bash', '-eux', 'x.sh'],
            ['bash', '-e', '--', 'x.sh'],
            ['sh', '-x', 'x.sh'],
            ['source', 'x.sh'],
            ['.', 'x.sh'],
        ):
            with self.subTest(argv=argv):
                self.events.clear()
                _text, is_error = self.run_(argv)
                self.assertTrue(is_error)
                self.assertEqual(len(self.cards()), 1, argv)
                self.assertIn('rm -rf zz-victim', self.cards()[0]['question'])
        self.assertEqual(self.machine.ran, [])

    def test_a_sourced_file_inside_a_script_is_read(self):
        self.write('lib.sh', BAD)
        self.write('main.sh', 'echo hi\nsource lib.sh\n. ./lib.sh\n')
        self.run_(['bash', 'main.sh'])
        self.assertIn('rm -rf zz-victim', self.cards()[0]['question'])
        self.assertEqual(self.machine.ran, [])

    def test_the_card_names_the_script_from_the_project_root(self):
        self.write('.varic-scratch/t.sh', BAD)
        self.run_(['bash', '.varic-scratch/t.sh'])
        question = self.cards()[0]['question']
        self.assertIn('`.varic-scratch/t.sh`', question)
        self.assertNotIn('..', question)
        self.assertNotIn('/private', question)


class PackageManagerOutputTest(_Case):
    def test_an_installed_executable_is_the_projects_not_the_agents(self):
        for rel, body in (
            ('.venv/bin/pip', '#!/usr/bin/env python3\nimport sys\n'),
            ('node_modules/.bin/vite', '#!/bin/sh\n' + BAD),
            ('vendor/bin/phpunit', '#!/bin/sh\n' + BAD),
        ):
            path = os.path.join(self.root, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w') as fh:
                fh.write(body)
        argvs = (
            ['.venv/bin/pip', 'install', '-r', 'requirements.txt'],
            ['node_modules/.bin/vite'],
            ['sh', 'vendor/bin/phpunit'],
        )
        for argv in argvs:
            with self.subTest(argv=argv):
                _text, is_error = self.run_(argv)
                self.assertFalse(is_error)
        self.assertEqual(self.cards(), [])
        self.assertEqual(self.machine.ran, [list(a) for a in argvs])


if __name__ == '__main__':
    unittest.main()
