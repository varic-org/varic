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

    def test_the_agent_knows_the_memory_it_has_and_the_most_the_worker_gives(self):
        flat = ' '.join(agent_prompt.task_prompt('/r', contained=True, vm=True,
                                                 memory=(8, 28, 'sysbox')).split())  # fmt: skip
        self.assertIn('this setup has 8 GB (this worker can give up to 28 GB', flat)
        flat = ' '.join(agent_prompt.task_prompt('/r', contained=True, vm=True,
                                                 memory=(12, 12, 'sysbox')).split())  # fmt: skip
        self.assertIn('this setup has 12 GB (all this worker can give)', flat)
        self.assertNotIn(
            'Memory: this setup', agent_prompt.task_prompt('/r', contained=True, vm=True)
        )

    def test_the_agent_never_names_the_vm_or_offers_to_enlarge_or_resume(self):
        flat = ' '.join(agent_prompt.task_prompt('/r', contained=True, vm=True).split())
        self.assertIn('call it "this worker"', flat)
        self.assertIn('never say VM, box, container, Sysbox, template or snapshot', flat)
        self.assertIn('Never offer to rerun setup elsewhere, enlarge or resize anything, or resume',
                      flat)  # fmt: skip
        self.assertIn('the size of worker that gives it', flat)
        self.assertNotIn('free -g', flat)  # the old "how much the VM has" stop

    def test_the_agent_installs_what_the_app_needs_and_never_stops_for_a_runtime(self):
        """Live 2026-12-18: no `node` on the worker, so the agent asked to skip the frontend."""
        from setup_engine.agent_prompt_vm import system_box

        flat = ' '.join(system_box().split())
        self.assertIn('you install whatever the app needs to run', flat)
        self.assertIn('is never a reason to stop or ask', flat)
        self.assertNotIn('you install whatever the app needs', agent_prompt.SYSTEM)


class TwoPromptsTest(unittest.TestCase):
    """A box run reads only box rules, a laptop run only laptop rules (2026-12-18)."""

    LAPTOP_ONLY = ('`sudo` is refused outright', 'Installing a language runtime is never yours',
                   '`open -a Docker`', 'not on the PATH', 'never work around it',
                   'installs a runtime, or runs something', 'a wrapped command always asks',
                   'every such command is put to the person as a question')  # fmt: skip

    def test_the_box_prompt_has_no_laptop_rule_and_keeps_the_shared_ones(self):
        from setup_engine.agent_prompt_vm import system_box

        box = ' '.join(system_box().split())
        for line in self.LAPTOP_ONLY:
            self.assertNotIn(line, box)
        for shared in ('Look first', 'setup-result', 'login_ok', 'make_test_login', 'LOCKFILE',
                       'Never fall back to part of the app', 'ask_user'):  # fmt: skip
            self.assertIn(shared, box)

    def test_the_box_prompt_lets_the_shell_run_and_names_a_stuck_step(self):
        from setup_core.classify import classify
        from setup_engine.agent_prompt_vm import system_box

        box = ' '.join(system_box().split())
        self.assertIn('chain with `&&`, pipe, use `bash -c`', box)
        self.assertIn('is stuck, not slow', box)
        # What the prompt promises is what the box runs.
        for argv in (['bash', '-c', 'npm ci && npm run build'], ['python3', '-c', 'print(1)']):
            verdict, _ = classify(argv, '', '/app', disposable=True, guarded=True, installs=True)
            self.assertEqual(verdict, 'run', argv)

    def test_the_laptop_prompt_keeps_its_rules(self):
        flat = ' '.join(agent_prompt.SYSTEM.split())
        for line in self.LAPTOP_ONLY:
            self.assertIn(line, flat)

    def test_the_session_gets_the_prompt_of_the_machine_it_runs_on(self):
        import types

        from setup_engine import session_open
        from setup_engine.agent_prompt_vm import system_box

        box = types.SimpleNamespace(machine=types.SimpleNamespace(plane='vm'))
        cage = types.SimpleNamespace(machine=types.SimpleNamespace(plane='cage'))
        self.assertEqual(session_open.system_for(box), system_box())
        self.assertEqual(session_open.system_for(cage), agent_prompt.SYSTEM)
        self.assertEqual(session_open.system_for(types.SimpleNamespace(machine=None)),
                         agent_prompt.SYSTEM)  # fmt: skip


class VmInstallsTest(unittest.TestCase):
    """The throwaway VM installs what the app needs; a cage and a laptop still refuse it."""

    def test_runtime_and_system_installs_run_in_the_vm_only(self):
        from setup_core.classify import classify
        from setup_core.vocab import RUN, STOP

        for argv in (['sudo', '-n', 'apt-get', 'install', '-y', 'nodejs'],
                     ['mise', 'install', 'node@20'], ['apt-get', 'install', '-y', 'nodejs']):  # fmt: skip
            vm_ = classify(argv, repo_root='/r', disposable=True, guarded=True, installs=True)
            self.assertEqual(vm_[0], RUN, argv)
            cage_ = classify(argv, repo_root='/r', disposable=True, guarded=True)
            self.assertEqual(cage_[0], STOP, argv)
        self.assertTrue(vm.VmMachine.installs)

    def test_sudo_judges_the_command_it_runs(self):
        from setup_core.classify import classify

        kw = {'repo_root': '/r', 'disposable': True, 'guarded': True, 'installs': True}
        for argv in (['curl', 'http://10.0.0.5/'], ['npm', 'ci'], ['pip', 'install', 'x']):
            self.assertEqual(classify(['sudo', '-E', *argv], **kw)[0], classify(argv, **kw)[0])


class OomKilledTest(unittest.TestCase):
    def test_reads_which_containers_docker_killed_for_memory(self):
        repo = tempfile.mkdtemp(prefix='vm-oom-')
        self.addCleanup(shutil.rmtree, repo, True)
        bin_ = os.path.join(repo, 'bin')
        os.mkdir(bin_)
        with open(os.path.join(bin_, 'docker'), 'w') as fh:
            fh.write('#!/bin/sh\n[ "$1" = ps ] && { echo a1; echo b2; exit 0; }\n'
                     '[ "$1" = inspect ] && printf "/app-web-1 true\\n/app-db-1 false\\n"\n'
                     'exit 0\n')  # fmt: skip
        os.chmod(os.path.join(bin_, 'docker'), 0o755)
        m = vm.VmMachine(repo, ssh=['env', f'PATH={bin_}:/usr/bin:/bin', 'sh', '-c'], name='o')
        # `#N` entries are this machine's own kernel kills, whatever the test host has had.
        self.assertEqual([n for n in m.oom_killed() if not n.startswith('#')], ['app-web-1'])

    def test_a_kill_from_before_this_run_is_not_this_runs(self):
        """`/proc/vmstat` counts since the VM booted: run 4's kill was still `1` after it."""
        from setup_engine import shell_checks

        repo = _repo()
        self.addCleanup(shutil.rmtree, repo, True)
        m = vm.VmMachine(repo, ssh=['sh', '-c'], name='b', memory=(12, 12, 'vm'))
        kills = ['#1']
        m.oom_killed = lambda: list(kills)
        m.start_container()
        self.addCleanup(shutil.rmtree, m.root, True)
        self.assertEqual(shell_checks.out_of_memory(m, 1, ['docker', 'run', 'x']), '')
        kills.append('#2')
        self.assertIn('out of memory', shell_checks.out_of_memory(m, 1, ['docker', 'run', 'x']))


class TimedOutContainerTest(unittest.TestCase):
    """Live 2026-12-18: a timed-out `docker run node npm ci` kept running beside each retry."""

    def test_only_run_is_labelled_and_compose_options_are_skipped(self):
        m = 'f00'
        tag = ['--label', 'varic.fg=f00']
        self.assertEqual(vm.labelled(['docker', 'run', 'node'], m), ['docker', 'run', *tag, 'node'])
        self.assertEqual(vm.labelled(['env', 'A=1', 'docker', 'run', 'x'], m),
                         ['env', 'A=1', 'docker', 'run', *tag, 'x'])  # fmt: skip
        self.assertEqual(vm.labelled(['docker', 'compose', '-f', 'a.yml', 'run', 'web'], m),
                         ['docker', 'compose', '-f', 'a.yml', 'run', *tag, 'web'])  # fmt: skip
        for same in (['docker', 'compose', 'exec', 'web', 'npm', 'run', 'dev'],
                     ['docker', 'compose', 'up', '-d'], ['npm', 'run', 'dev']):  # fmt: skip
            self.assertEqual(vm.labelled(same, m), same)

    def test_a_timed_out_command_removes_the_container_it_started(self):
        repo = _repo()
        self.addCleanup(shutil.rmtree, repo, True)
        bin_ = tempfile.mkdtemp(prefix='vm-fg-')
        self.addCleanup(shutil.rmtree, bin_, True)
        calls = os.path.join(bin_, 'calls')
        with open(os.path.join(bin_, 'docker'), 'w') as fh:
            fh.write(f'#!/bin/sh\necho "$@" >> {calls}\n'
                     '[ "$1" = run ] && exec sleep 30\n'
                     '[ "$1" = ps ] && { echo c0ffee; exit 0; }\nexit 0\n')  # fmt: skip
        os.chmod(os.path.join(bin_, 'docker'), 0o755)
        m = vm.VmMachine(repo, ssh=['env', f'PATH={bin_}:/usr/bin:/bin', 'sh', '-c'], name='fg')
        m.start_container()
        self.addCleanup(shutil.rmtree, m.root, True)
        done = m.run(['docker', 'run', 'node', 'npm', 'ci'], cwd='', timeout_s=1)
        self.assertEqual(done['exit_code'], TIMED_OUT_EXIT)
        with open(calls) as fh:
            said = fh.read()
        self.assertIn('run --label varic.fg=', said)
        self.assertIn('ps -q --filter label=varic.fg=', said)
        self.assertIn('rm -f c0ffee', said)


class ViaTest(unittest.TestCase):
    def test_via_carries_the_ssh_argv_and_the_line_as_one_quoted_command(self):
        repo = tempfile.mkdtemp(prefix='vm-via-')
        self.addCleanup(shutil.rmtree, repo, True)
        m = vm.VmMachine(repo, ssh=['sh', '-c'], via=['sh', '-c'], name='v')
        self.assertEqual(m._argv("echo 'a b'"), ['sh', '-c', "sh -c 'echo '\"'\"'a b'\"'\"''"])
        self.assertEqual(m._ssh("echo 'a b'").stdout.decode(), 'a b\n')


class NoTestBrowsersTest(unittest.TestCase):
    """Every box command skips test tools' browser downloads; the project can still ask."""

    def test_the_env_file_skips_test_browser_downloads(self):
        from setup_engine.vm import env_file

        text = env_file({'K': 'v'})
        for line in ("export CYPRESS_INSTALL_BINARY=0", "export PUPPETEER_SKIP_DOWNLOAD=1",
                     "export PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1", "export K=v"):  # fmt: skip
            self.assertIn(line, text)

    def test_the_projects_own_value_wins(self):
        from setup_engine.vm import env_file

        self.assertIn(
            'export CYPRESS_INSTALL_BINARY=1\n', env_file({'CYPRESS_INSTALL_BINARY': '1'})
        )


if __name__ == '__main__':
    unittest.main()
