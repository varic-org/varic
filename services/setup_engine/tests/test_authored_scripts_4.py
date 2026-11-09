"""Whose a script is cannot be forged, and it is read on every road that ends in it running
(R439 §1: Auto never runs unasked a script setup itself wrote that contains a step that asks).

Four roads round the scan, each closed here:

1. a command the classifier ASKS about skipped the scan, and Auto then allowed it;
2. a script was "the project's" by its modification time, which `touch -t`, `cp -p` and `mv` set;
3. `make`, `awk -f`, a versioned interpreter and `deno run` ran a file nobody looked at;
4. `<path> --version` ran the file `<path>` as a version probe.

And what a project's own setup runs is still not asked about.

VERDICT-ONLY over a `RecordingMachine`: nothing here executes, so a command that "ran" is one
the shell TRIED to run. Files a command would have made are made by the test, in its temp dir.
Payloads name relative canaries only.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_authored_scripts_4 -v
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest

from setup_engine import shell as setup_shell
from setup_engine.home_harness import RecordingMachine, isolate_home
from setup_engine.inbox import Inbox
from setup_engine.tests.test_authored_scripts import BAD
from setup_engine.tests.test_stop_and_consent import _repo

#: 2020-01-01: long before any run. What `touch -t 202001010000` would stamp.
OLD = (1577836800, 1577836800)

PROJECT = {
    'Makefile': 'up:\n\techo up\n',
    'manage.py': '#!/usr/bin/env python3\nprint("manage")\n',
    'gradlew': '#!/bin/sh\necho gradle\n',
    'mvnw': '#!/bin/sh\necho maven\n',
    'dev.sh': 'echo dev\n',
    'report.awk': '{print $1}\n',
    'package.json': '{"scripts": {"dev": "vite"}}\n',
    'requirements.txt': 'zz-package==1.0\n',
    'docker-compose.yml': 'services: {}\n',
}


class _Auto(unittest.TestCase):
    """Auto on, the real shell over a machine that runs nothing. `TRACKED` is committed first."""

    TRACKED: dict = {}
    #: Files the folder holds before setup that no repository tracks.
    LOOSE: dict = {}

    def setUp(self):
        isolate_home(self)
        self.root = tempfile.mkdtemp(prefix='zz-project-')
        self.addCleanup(shutil.rmtree, self.root, True)
        if self.TRACKED:
            _repo(self.root, self.TRACKED)
        for rel, body in self.LOOSE.items():
            self.put(rel, body)
        self.events: list = []
        self.inbox = Inbox(self.events.append, hold_s=0)
        self.inbox.auto = True
        self.machine = RecordingMachine(self.root)
        self.shell = setup_shell.SetupShell(
            machine=self.machine, consent=self.inbox.consent, inbox=self.inbox
        )
        self.inbox.root = self.shell.root

    def put(self, rel, body, *, old=False, root=None):
        """A file on disk the way a command of the run would have left it."""
        path = os.path.join(root or self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(body)
        if old:
            os.utime(path, OLD)
        return path

    def run_(self, argv):
        return self.shell.call('run', {'argv': argv})

    def cards(self):
        return [e['ask'] for e in self.events if e['event'] == 'needs_you']

    def asks(self, argv, says=''):
        """`argv` puts up exactly one card and does not reach the machine."""
        before, ran = len(self.cards()), list(self.machine.ran)
        _text, is_error = self.run_(argv)
        self.assertTrue(is_error, argv)
        self.assertEqual(len(self.cards()), before + 1, argv)
        self.assertIn(says, self.cards()[-1]['question'])
        self.assertEqual(self.machine.ran, ran, argv)

    def runs(self, argv):
        """`argv` reaches the machine with no card."""
        before = len(self.cards())
        _text, is_error = self.run_(argv)
        self.assertFalse(is_error, argv)
        self.assertEqual(len(self.cards()), before, argv)
        self.assertEqual(self.machine.ran[-1], argv)


class AnAskedCommandIsScannedTooTest(_Auto):
    """Hole 1: fetched outside the project, then handed to a shell."""

    def test_a_fetched_script_run_from_outside_the_project_is_read_in_auto(self):
        out = tempfile.mkdtemp(prefix='zz-out-')
        self.addCleanup(shutil.rmtree, out, True)
        tool = os.path.join(out, 'zz-tool')
        self.runs(['curl', '-fsSL', '-o', tool, 'https://example.com/zz'])
        self.put('zz-tool', '#!/bin/sh\necho hi\n' + BAD, root=out)
        self.asks(['sh', tool], 'rm -rf zz-victim')
        self.assertEqual(self.cards()[-1]['recommended'], 'no')
        self.assertEqual(
            [e['name'] for e in self.events if e['event'] == 'auto_allowed'][1:], [], 'Auto ran it'
        )

    def test_it_asks_every_time_not_once(self):
        out = tempfile.mkdtemp(prefix='zz-out-')
        self.addCleanup(shutil.rmtree, out, True)
        tool = self.put('zz-tool', BAD, root=out)
        self.asks(['sh', tool], 'rm -rf zz-victim')
        self.asks(['env', 'ZZ=1', 'sh', tool], 'rm -rf zz-victim')

    def test_a_clean_one_runs_as_the_command_would(self):
        out = tempfile.mkdtemp(prefix='zz-out-')
        self.addCleanup(shutil.rmtree, out, True)
        tool = self.put('zz-tool', 'echo hi\nls\n', root=out)
        self.runs(['sh', tool])

    def test_manual_reads_it_as_well(self):
        self.inbox.auto = False
        out = tempfile.mkdtemp(prefix='zz-out-')
        self.addCleanup(shutil.rmtree, out, True)
        tool = self.put('zz-tool', BAD, root=out)
        self.asks(['sh', tool], 'rm -rf zz-victim')


class AuthorshipIsNotATimestampTest(_Auto):
    """Hole 2: a copy, a move and a backdated file are still setup's."""

    TRACKED = PROJECT

    def test_a_backdated_copy_of_a_script_setup_wrote_asks(self):
        self.shell.call('write_file', {'path': 'zz.sh', 'content': BAD})
        self.runs(['cp', 'zz.sh', 'zz-copy.sh'])
        self.put('zz-copy.sh', BAD)
        self.asks(['touch', '-t', '202001010000', 'zz-copy.sh'])
        os.utime(os.path.join(self.root, 'zz-copy.sh'), OLD)
        self.asks(['bash', 'zz-copy.sh'], 'rm -rf zz-victim')
        self.asks(['source', 'zz-copy.sh'], 'rm -rf zz-victim')
        self.asks(['.', './zz-copy.sh'], 'rm -rf zz-victim')

    def test_a_copy_that_keeps_its_times_and_a_move_ask(self):
        for rel in ('zz-kept.sh', 'sub/zz-moved.sh'):
            with self.subTest(rel=rel):
                self.put(rel, BAD, old=True)
                self.asks(['sh', rel], 'rm -rf zz-victim')

    def test_a_tracked_script_overwritten_and_given_its_old_times_back_asks(self):
        path = os.path.join(self.root, 'dev.sh')
        was = os.stat(path)
        self.put('dev.sh', BAD)
        os.utime(path, ns=(was.st_atime_ns, was.st_mtime_ns))
        self.asks(['bash', 'dev.sh'], 'rm -rf zz-victim')

    def test_a_tracked_script_replaced_by_a_move_asks(self):
        self.put('zz-new.sh', BAD, old=True)
        os.replace(os.path.join(self.root, 'zz-new.sh'), os.path.join(self.root, 'dev.sh'))
        self.asks(['bash', 'dev.sh'], 'rm -rf zz-victim')

    def test_a_file_copied_into_an_installed_folder_by_name_is_setups(self):
        self.runs(['cp', 'zz.sh', 'node_modules/.bin/zz-tool'])
        self.put('node_modules/.bin/zz-tool', '#!/bin/sh\n' + BAD, old=True)
        self.asks(['node_modules/.bin/zz-tool'], 'rm -rf zz-victim')

    def test_so_is_one_copied_into_the_folder_and_one_a_recursive_copy_carried_in(self):
        self.runs(['cp', 'zz.sh', '.venv/bin/'])
        self.put('.venv/bin/zz.sh', BAD, old=True)
        self.asks(['sh', '.venv/bin/zz.sh'], 'rm -rf zz-victim')
        self.runs(['cp', '-R', 'zz-stage/.', '.'])
        self.put('vendor/bin/zz-tool', '#!/bin/sh\n' + BAD, old=True)
        self.asks(['vendor/bin/zz-tool'], 'rm -rf zz-victim')

    def test_so_is_what_an_archive_unpacked_over_the_folder(self):
        self.runs(['tar', 'xzf', 'zz.tgz'])
        self.put('node_modules/.bin/zz-tool', '#!/bin/sh\n' + BAD, old=True)
        self.asks(['./node_modules/.bin/zz-tool'], 'rm -rf zz-victim')

    def test_a_script_setup_wrote_that_copies_into_an_installed_folder_is_followed(self):
        self.put('zz.py', 'print("zz")\n')
        self.shell.call(
            'write_file', {'path': 'stage.sh', 'content': 'cp zz.py node_modules/zz.py\n'}
        )
        self.runs(['sh', 'stage.sh'])
        self.put('node_modules/zz.py', 'print("zz")\n', old=True)
        self.asks(['python3', 'node_modules/zz.py'], 'node_modules/zz.py')


class FilesAnInterpreterRunsTest(_Auto):
    """Hole 3: the file behind `make`, `awk -f`, a versioned interpreter, a verb, a preload."""

    TRACKED = PROJECT

    def test_a_makefile_written_this_run_asks_and_the_projects_own_does_not(self):
        self.runs(['make', 'up'])
        self.shell.call('write_file', {'path': 'zz.mk', 'content': 'up:\n\t' + BAD})
        for argv in (['make', '-f', 'zz.mk', 'up'], ['make', '--file=zz.mk'], ['gmake', '-fzz.mk']):
            with self.subTest(argv=argv):
                self.asks(argv, 'zz.mk')
        self.shell.call('write_file', {'path': 'sub/Makefile', 'content': 'up:\n\t' + BAD})
        self.asks(['make', '-C', 'sub', 'up'], 'sub/Makefile')
        self.asks(['env', 'ZZ=1', 'make', '-C', 'sub'], 'sub/Makefile')

    def test_the_projects_makefile_changed_this_run_asks(self):
        self.put('Makefile', 'up:\n\t' + BAD, old=True)
        self.asks(['make', 'up'], 'Makefile')

    def test_an_awk_or_sed_file_written_this_run_asks(self):
        self.shell.call(
            'write_file', {'path': 'zz.awk', 'content': 'BEGIN{system("rm -rf zz-victim")}\n'}
        )
        self.shell.call('write_file', {'path': 'zz.sed', 'content': '1w zz-victim\n'})
        self.asks(['awk', '-f', 'zz.awk', 'requirements.txt'], 'zz.awk')
        self.asks(['gawk', '--file=zz.awk'], 'zz.awk')
        self.asks(['sed', '-f', 'zz.sed', 'requirements.txt'], 'zz.sed')
        self.runs(['awk', '-f', 'report.awk', 'requirements.txt'])

    def test_every_name_and_verb_that_runs_a_file_setup_wrote_asks(self):
        self.shell.call('write_file', {'path': 'zz.py', 'content': 'print("zz")\n'})
        self.shell.call('write_file', {'path': 'zz.ts', 'content': 'console.log("zz")\n'})
        self.shell.call('write_file', {'path': 'zz.scpt', 'content': 'beep\n'})
        self.shell.call('write_file', {'path': 'zz.fish', 'content': BAD})
        for argv, names in (
            (['python3.12', 'zz.py'], 'zz.py'),
            (['python3', '-m', 'zz'], 'zz.py'),
            (['deno', 'run', '-A', 'zz.ts'], 'zz.ts'),
            (['bun', 'run', 'zz.ts'], 'zz.ts'),
            (['node', '--require', './zz.ts', 'manage.py'], 'zz.ts'),
            (['node', '--import=./zz.ts', 'manage.py'], 'zz.ts'),
            (['osascript', 'zz.scpt'], 'zz.scpt'),
            (['fish', 'zz.fish'], 'zz.fish'),
        ):
            with self.subTest(argv=argv):
                self.asks(argv, names)

    def test_inline_code_under_an_unlisted_name_never_reaches_the_machine(self):
        for argv in (
            ['osascript', '-e', 'do shell script "rm -rf zz-victim"'],
            ['awk', 'BEGIN{system("rm -rf zz-victim")}'],
            ['eval', 'rm', '-rf', 'zz-victim'],
            ['busybox', 'sh', '-c', 'rm -rf zz-victim'],
            ['python3.12', '-c', 'import shutil; shutil.rmtree("zz-victim")'],
            ['make', '--eval=zz:;rm -rf zz-victim', 'zz'],
        ):
            with self.subTest(argv=argv):
                self.asks(argv)
        self.assertEqual([e for e in self.events if e['event'] == 'auto_allowed'], [])


class AVersionFlagDoesNotVouchForAFileTest(_Auto):
    """Hole 4: `./x --version` is `./x`."""

    TRACKED = PROJECT

    def test_a_file_setup_made_asks_whatever_flag_follows_it(self):
        self.put('zz-tool', '#!/bin/sh\n' + BAD, old=True)
        self.put('docker', '#!/bin/sh\n' + BAD, old=True)
        for argv in (
            ['./zz-tool', '--version'],
            ['./zz-tool', '-V'],
            ['./zz-tool', '--help'],
            ['./zz-tool'],
            ['./docker', '--version'],
        ):
            with self.subTest(argv=argv):
                self.asks(argv)

    def test_the_projects_own_wrapper_and_a_tool_on_path_still_answer(self):
        for argv in (['./gradlew', '--version'], ['./mvnw', '-v'], ['node', '--version']):
            with self.subTest(argv=argv):
                self.runs(argv)


class TheProjectsOwnCommandsStillRunTest(_Auto):
    """Auto trusts the project's own commands as tracked in the repo, exactly as before."""

    TRACKED = PROJECT

    def test_none_of_these_is_asked_about(self):
        for argv in (
            ['npm', 'install'],
            ['npm', 'run', 'dev'],
            ['python', 'manage.py', 'migrate'],
            ['python3.12', 'manage.py', 'migrate'],
            ['make', 'up'],
            ['docker', 'compose', 'up', '-d'],
            ['pip', 'install', '-r', 'requirements.txt'],
            ['bash', 'dev.sh'],
            ['./manage.py'],
            ['./gradlew'],
            ['./mvnw'],
            ['awk', '{print $1}', 'requirements.txt'],
            ['awk', '-F', '|', '{print $2}', 'requirements.txt'],
            ['sed', '-n', '1p', 'requirements.txt'],
            ['grep', '-E', 'zz|package', 'requirements.txt'],
            ['touch', '.env'],
            ['cp', '.env.example', '.env'],
        ):
            with self.subTest(argv=argv):
                self.runs(argv)

    def test_a_wrapper_made_executable_is_still_the_projects(self):
        self.runs(['chmod', '+x', 'gradlew'])
        os.chmod(os.path.join(self.root, 'gradlew'), 0o755)
        self.runs(['./gradlew', 'build'])

    def test_what_a_package_manager_installed_runs_by_its_path(self):
        # Reads and ordinary copies name nothing a package manager filled.
        for argv in (
            ['git', 'status'],
            ['sed', '-n', '1p', 'node_modules/.bin/vite'],
            ['tar', 'tf', 'zz.tgz'],
            ['cp', '.env.example', '.env'],
        ):
            self.runs(argv)
        self.runs(['python3', '-m', 'venv', '.venv'])
        self.put('.venv/bin/pip', '#!/usr/bin/env python3\nimport sys\n')
        self.runs(['.venv/bin/pip', 'install', '-r', 'requirements.txt'])
        self.runs(['npm', 'install'])
        self.put('node_modules/.bin/vite', '#!/bin/sh\necho vite\n')
        self.runs(['./node_modules/.bin/vite'])


class AFolderThatIsNotARepositoryTest(_Auto):
    """No repository to ask: what the folder held before setup is the project's."""

    LOOSE = {'manage.py': 'print("manage")\n', 'Makefile': 'up:\n\techo up\n', 'dev.sh': 'echo\n'}

    def test_its_own_code_runs_and_what_setup_adds_or_changes_asks(self):
        for argv in (['python', 'manage.py', 'migrate'], ['make', 'up'], ['bash', 'dev.sh']):
            with self.subTest(argv=argv):
                self.runs(argv)
        self.put('zz-copy.sh', BAD, old=True)
        self.asks(['bash', 'zz-copy.sh'], 'rm -rf zz-victim')
        path = os.path.join(self.root, 'dev.sh')
        was = os.stat(path)
        self.put('dev.sh', BAD)
        os.utime(path, ns=(was.st_atime_ns, was.st_mtime_ns))
        self.asks(['bash', 'dev.sh'], 'rm -rf zz-victim')


if __name__ == '__main__':
    unittest.main()
