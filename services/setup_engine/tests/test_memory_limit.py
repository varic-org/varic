"""Setup's container gets the box's memory, and running out of it says what to do next.

2026-12-12, uat: a fixed 4 GB cap OOM-killed a Django + Celery + Next.js project's worker
(exit 137) and setup ended "Blocked" asking for "shell access and 8 GiB". Now the cap is the
box's memory less a reserve, and exit 137 tells the agent -- and through it the person --
it ran out of memory and the next step.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_memory_limit -v
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest

from setup_engine import container, shell_checks
from setup_engine.home_harness import isolate_home
from setup_engine.shell import SetupShell

GB = 1024 * 1024 * 1024


def _ran(out='', code=0):
    return subprocess.CompletedProcess([], code, stdout=out, stderr='')


class LimitTest(unittest.TestCase):
    def test_the_box_keeps_a_reserve_and_setup_gets_the_rest(self):
        self.assertEqual(container.memory_limit(8192), 8192 - 1228)
        self.assertEqual(container.memory_limit(16384), 16384 - 2457)
        self.assertEqual(container.memory_limit(4096), 4096 - 1024)

    def test_an_unread_box_keeps_the_old_default(self):
        self.assertEqual(container.memory_limit(0), container.MEMORY_MB)

    def test_the_engine_is_asked_not_the_host(self):
        seen = []

        def run(argv, **kw):
            seen.append(argv)
            return _ran('Docker version 27') if '--version' in argv else _ran(str(16 * GB))

        rt = container.detect(run=run, candidates=('docker',))
        self.assertEqual(rt.mem_total_mb, 16384)
        self.assertEqual(seen[1], ['docker', 'info', '--format', '{{.MemTotal}}'])
        asked = []
        podman = container.engine_memory_mb(
            'podman', run=lambda a, **k: asked.append(a) or _ran(str(GB))
        )
        self.assertEqual(podman, 1024)
        self.assertEqual(asked[0][-1], '{{.Host.MemTotal}}')

    def test_an_engine_that_does_not_answer_is_zero(self):
        self.assertEqual(container.engine_memory_mb('docker', run=lambda a, **k: _ran('', 1)), 0)
        self.assertEqual(container.engine_memory_mb('docker', run=lambda a, **k: _ran('n/a')), 0)

    def test_the_container_argv_carries_the_measured_limit(self):
        rt = container.Runtime(bin='docker', mem_total_mb=16384)
        argv = container.run_argv(rt, image='node:22', name='n', workspace='/w')
        self.assertEqual(argv[argv.index('--memory') + 1], f'{16384 - 2457}m')


class _Rt:
    def __init__(self, total):
        self.mem_total_mb = total


class _Cage:
    def __init__(self, total):
        self.runtime = _Rt(total)


class NoteTest(unittest.TestCase):
    def test_only_a_kill_gets_the_note(self):
        self.assertEqual(shell_checks.out_of_memory(_Cage(8192), 1), '')

    def test_a_box_note_names_its_memory_and_the_next_step(self):
        note = shell_checks.out_of_memory(_Cage(8192), 137)
        self.assertIn('out of memory', note)
        self.assertIn('8192 MB', note)
        self.assertIn('Next: move the project to a box with more than 8192 MB', note)
        self.assertIn('--concurrency=1', note)

    def test_this_computer_is_told_to_free_memory(self):
        note = shell_checks.out_of_memory(object(), -9)
        self.assertIn('this computer', note)
        self.assertIn('more memory', note)


class ShellTest(unittest.TestCase):
    def test_a_killed_command_reaches_the_agent_with_the_note(self):
        isolate_home(self)
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        shell = SetupShell(root, consent=lambda *a: True)
        text, is_error = shell.call('run', {'argv': ['sh', '-c', 'kill -9 $$']})
        self.assertTrue(is_error)
        self.assertIn('VARIC: exit 137 = killed, almost always out of memory', text)


if __name__ == '__main__':
    unittest.main()
