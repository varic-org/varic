"""`vm_size`: a setup box's size, and what the person hears when the project runs out of memory.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_vm_size -v
"""

from __future__ import annotations

import re
import unittest

from setup_engine import shell_checks, verdict, vm_size

GB = 1 << 30
#: Varic's machinery, never named to the person (owner decision 2026-12-17).
INTERNAL = re.compile(r'\b(vm|box|container|sysbox|template|snapshot|lima)\b', re.IGNORECASE)


class SizeTest(unittest.TestCase):
    def test_a_learned_peak_gets_half_again_and_a_gb(self):
        self.assertEqual(vm_size.fit_gb(6000), 10)
        self.assertEqual(vm_size.fit_gb(100), vm_size.LEAST_GB)
        gb = vm_size.memory_gb('sysbox', total=int(31.3 * GB), peak_mb=6000)
        self.assertEqual(gb, 10)

    def test_a_learned_peak_never_goes_past_the_worker(self):
        gb = vm_size.memory_gb('sysbox', total=int(15.3 * GB), peak_mb=20000)
        self.assertEqual(gb, 12)

    def test_the_worker_size_to_ask_for(self):
        self.assertEqual(vm_size.worker_for(12, 'sysbox'), 16)
        self.assertEqual(vm_size.worker_for(18, 'sysbox'), 32)
        self.assertEqual(vm_size.worker_for(12, 'vm'), 32)


class ShortOfMemoryTest(unittest.TestCase):
    def test_a_box_at_the_workers_most_asks_for_a_bigger_worker(self):
        said = vm_size.short_of_memory(8, 8, 'sysbox')
        self.assertEqual(
            said,
            'This project needs about 12 GB of memory to run; this worker can give it 8 GB. '
            'Use a worker with at least 16 GB of memory, then run setup again.',
        )

    def test_a_box_smaller_than_the_worker_can_give_says_run_again(self):
        said = vm_size.short_of_memory(8, 28, 'sysbox')
        self.assertIn('ran out of memory at 8 GB', said)
        self.assertIn('up to 28 GB', said)
        self.assertTrue(said.endswith('run setup again.'))
        self.assertNotIn('Use a worker', said)

    def test_the_person_never_hears_of_the_machinery(self):
        for limit, most in ((8, 8), (12, 12), (8, 28), (20, 24)):
            for kind in ('vm', 'sysbox'):
                said = vm_size.short_of_memory(limit, most, kind)
                self.assertIsNone(INTERNAL.search(said), said)
                self.assertNotIn('resume', said)
                self.assertNotIn('enlarge', said.lower())


class _Vm:
    """A setup VM's machine as `shell_checks` and `verdict` read it."""

    def __init__(self, killed=()):
        self.memory = (8, 8, 'sysbox')
        self.oom = False
        self.oom_seen: set = set()
        self.killed = list(killed)

    def oom_killed(self):
        return self.killed


class OutOfMemoryTest(unittest.TestCase):
    def test_a_kill_inside_a_docker_run_that_exited_1_is_still_memory(self):
        """Live 2026-12-18: `docker run --rm node npm run build:next` exited 1; its Next.js
        worker had been killed for memory, and only the box's kernel counter said so."""
        vm = _Vm(killed=['#1'])
        note = shell_checks.out_of_memory(vm, 1, ['docker', 'run', '--rm', 'node', 'npm'])
        self.assertIn('a process was killed at the 8 GB', note)
        self.assertTrue(vm.oom)
        self.assertEqual(shell_checks.out_of_memory(vm, 1, ['docker', 'run', 'x']), '')

    def test_a_container_killed_for_memory_is_named_though_compose_exited_0(self):
        vm = _Vm(killed=['app-web-1'])
        note = shell_checks.out_of_memory(vm, 0, ['docker', 'compose', 'ps'])
        self.assertIn('`app-web-1` was killed at the 8 GB', note)
        self.assertIn(vm_size.short_of_memory(8, 8, 'sysbox'), note)
        self.assertTrue(vm.oom)
        self.assertEqual(shell_checks.out_of_memory(vm, 0, ['docker', 'compose', 'ps']), '')

    def test_a_killed_command_in_the_vm_gets_the_plain_sentence(self):
        vm = _Vm()
        note = shell_checks.out_of_memory(vm, 137, ['npm', 'run', 'build'])
        self.assertIn('the command was killed', note)
        self.assertIn('Use a worker with at least 16 GB', note)
        self.assertNotIn('this computer', note)

    def test_a_command_with_nothing_killed_says_nothing(self):
        vm = _Vm()
        self.assertEqual(shell_checks.out_of_memory(vm, 0, ['docker', 'compose', 'up']), '')
        self.assertEqual(shell_checks.out_of_memory(vm, 0, ['ls']), '')
        self.assertFalse(vm.oom)

    def test_the_stop_is_varics_sentence_not_the_agents(self):
        vm = _Vm()
        agent = 'Out of memory. (a) Rerun setup on a VM with more memory (b) Enlarge this VM'
        self.assertEqual(verdict.ran_out(vm, agent), agent)  # nothing was killed in this run
        vm.oom = True
        self.assertEqual(verdict.ran_out(vm, agent), vm_size.short_of_memory(8, 8, 'sysbox'))
        self.assertEqual(verdict.ran_out(vm, 'An API key is needed.'), 'An API key is needed.')
        self.assertEqual(verdict.ran_out(vm, ''), '')


if __name__ == '__main__':
    unittest.main()
