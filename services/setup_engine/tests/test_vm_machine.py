"""`VmMachine` carries the cage's contract over SSH. Here the "ssh" is `sh -c` on this
machine, so the real code paths (copy-in, env file, run, write, timeout, containment) run
with no VM. The live VM proof is docs/SETUP_VM_PLAN.md step 2.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_vm_machine -v
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest

from setup_engine import agent_prompt, vm
from setup_engine.cage import TIMED_OUT_EXIT, BoxFault
from setup_engine.home_harness import isolate_module_home

setUpModule = isolate_module_home


def _repo() -> str:
    d = tempfile.mkdtemp(prefix='vm-repo-')
    with open(os.path.join(d, 'a.txt'), 'w') as fh:
        fh.write('hi\n')
    subprocess.run(['git', 'init', '-q', d], check=True)
    subprocess.run(['git', '-C', d, 'add', '-A'], check=True)
    return d


class VmMachineTest(unittest.TestCase):
    def setUp(self):
        self.repo = _repo()
        self.addCleanup(shutil.rmtree, self.repo, True)
        self.m = vm.VmMachine(self.repo, ssh=['sh', '-c'], env={'TOKEN': "it's $x"}, name='t')
        self.m.start_container()
        self.addCleanup(shutil.rmtree, self.m.root, True)

    def test_checkout_is_copied_in_and_is_a_git_repository(self):
        self.assertTrue(self.m.root.endswith('/varic/t'))
        self.assertTrue(os.path.isfile(os.path.join(self.m.root, 'a.txt')))
        done = self.m.run(['git', 'ls-files'], cwd=self.m.root, timeout_s=30)
        self.assertEqual(done['output'].split(), ['a.txt'])
        self.assertTrue(self.m.tracked('a.txt'))

    def test_secrets_reach_the_command_and_never_its_argv(self):
        done = self.m.run(['sh', '-c', 'printf %s "$TOKEN"'], cwd=self.m.root, timeout_s=30)
        self.assertEqual(done['output'].strip(), "it's $x")
        self.assertNotIn('TOKEN', vm.remote(['true'], cwd='/x'))

    def test_a_saved_secret_is_sent_before_the_next_command(self):
        self.m.env['LATER'] = 'v2'
        done = self.m.run(['sh', '-c', 'printf %s "$LATER"'], cwd=self.m.root, timeout_s=30)
        self.assertEqual(done['output'].strip(), 'v2')

    def test_write_lands_in_the_project_and_containment_holds(self):
        self.m.write('sub/b.txt', 'x\n')
        self.assertTrue(self.m.isdir('sub'))
        self.assertFalse(self.m.isdir('nope'))
        with self.assertRaises(ValueError):
            self.m.resolve('../escape')

    def test_a_command_that_ran_out_of_time_is_never_success(self):
        done = self.m.run(['sleep', '20'], cwd=self.m.root, timeout_s=1)
        self.assertEqual(done['exit_code'], TIMED_OUT_EXIT)

    def test_no_target_is_the_boxs_fault(self):
        with self.assertRaises(BoxFault):
            vm.VmMachine(self.repo, ssh=[])


class VmGuardTest(unittest.TestCase):
    """A tracked file a command changes INSIDE the VM is seen and put back there."""

    def setUp(self):
        self.repo = _repo()
        self.addCleanup(shutil.rmtree, self.repo, True)
        self.m = vm.VmMachine(self.repo, ssh=['sh', '-c'], name='g')
        self.g = self.m.tracked_guard()
        self.addCleanup(shutil.rmtree, self.m.root, True)

    def _edit(self):
        self.m.run(['sh', '-c', 'echo changed > a.txt'], cwd=self.m.root, timeout_s=30)

    def test_a_changed_tracked_file_is_seen_and_put_back(self):
        self.assertTrue(self.g.pristine('a.txt'))
        self._edit()
        self.assertEqual(self.g.changed(), ['a.txt'])
        self.assertFalse(self.g.pristine('a.txt'))
        self.assertEqual(self.g.restore(['a.txt']), [])
        with open(os.path.join(self.m.root, 'a.txt')) as fh:
            self.assertEqual(fh.read(), 'hi\n')
        self.assertEqual(self.g.changed(), [])

    def test_an_allowed_change_is_kept_and_no_longer_reported(self):
        self._edit()
        self.g.keep(['a.txt'])
        self.assertEqual(self.g.changed(), [])

    def test_an_untracked_file_is_not_pristine(self):
        self.m.write('new.txt', 'x')
        self.assertFalse(self.g.pristine('new.txt'))

    def test_the_shell_uses_the_vms_guard(self):
        from setup_engine.shell import SetupShell

        shell = SetupShell(self.m.root, machine=self.m)
        self.assertIsInstance(shell._guard, vm.VmGuard)


class VmEgressGuardTest(unittest.TestCase):
    """Only a VM whose firewall table reads back is guarded; only then is inline code not asked."""

    def _machine(self, table_there: bool):
        repo = _repo()
        self.addCleanup(shutil.rmtree, repo, True)
        bin_dir = tempfile.mkdtemp(prefix='fake-sudo-')
        self.addCleanup(shutil.rmtree, bin_dir, True)
        with open(os.path.join(bin_dir, 'sudo'), 'w') as fh:
            fh.write('#!/bin/sh\nexit %d\n' % (0 if table_there else 1))
        os.chmod(os.path.join(bin_dir, 'sudo'), 0o755)
        old = os.environ['PATH']
        os.environ['PATH'] = f'{bin_dir}:{old}'
        self.addCleanup(os.environ.__setitem__, 'PATH', old)
        m = vm.VmMachine(repo, ssh=['sh', '-c'], name=f'e{int(table_there)}')
        m.start_container()
        self.addCleanup(shutil.rmtree, m.root, True)
        return m

    def test_a_vm_with_the_firewall_is_guarded_and_runs_inline_code(self):
        from setup_core.classify import classify
        from setup_core.vocab import RUN

        m = self._machine(True)
        self.assertTrue(m.guarded)
        verdict, _ = classify(['python3', '-c', 'print(1)'], repo_root=m.root, disposable=True,
                              guarded=m.guarded)  # fmt: skip
        self.assertEqual(verdict, RUN)

    def test_a_vm_without_it_is_not_guarded_and_asks(self):
        from setup_core.classify import classify
        from setup_core.vocab import ASK

        m = self._machine(False)
        self.assertFalse(m.guarded)
        verdict, _ = classify(['python3', '-c', 'print(1)'], repo_root=m.root, disposable=True,
                              guarded=m.guarded)  # fmt: skip
        self.assertEqual(verdict, ASK)


class VmPromptTest(unittest.TestCase):
    def test_the_vm_prompt_says_docker_is_there_and_the_cage_one_is_not_given(self):
        text = agent_prompt.task_prompt('/r', contained=True, vm=True)
        self.assertIn('Docker and Docker Compose', text)
        self.assertNotIn('read-only', text)
        self.assertIn('read-only', agent_prompt.task_prompt('/r', contained=True))


class ViaTest(unittest.TestCase):
    def test_via_carries_the_ssh_argv_and_the_line_as_one_quoted_command(self):
        repo = tempfile.mkdtemp(prefix='vm-via-')
        self.addCleanup(shutil.rmtree, repo, True)
        m = vm.VmMachine(repo, ssh=['sh', '-c'], via=['sh', '-c'], name='v')
        self.assertEqual(m._argv("echo 'a b'"), ['sh', '-c', "sh -c 'echo '\"'\"'a b'\"'\"''"])
        self.assertEqual(m._ssh("echo 'a b'").stdout.decode(), 'a b\n')


if __name__ == '__main__':
    unittest.main()
