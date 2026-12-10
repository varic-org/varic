"""R743 §4, structurally: a runbook that ran on a runtime setup installed itself is not saved.

The blocklist (`classify_runtime`) cannot be complete; the cage ran `bash -c "bash <(curl -fsSL
https://pyenv.run)"`. Whatever the road, a pyenv python used afterwards is found by what the
commands and processes resolve to. The cage test needs docker or podman with `alpine:3`.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_runtime_audit -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

from setup_core import flag
from setup_engine import cage as setup_cage
from setup_engine import container, runtime_audit
from setup_engine import shell as setup_shell
from setup_engine.home_harness import isolate_home
from setup_engine.tests.test_cage_timeout import _ENV, _live_runtime
from setup_engine.tests.test_conversation import _Harness

PYENV_PY = '.pyenv/versions/3.9.5/bin/python'


def _plant(home: str) -> str:
    """What `bash <(curl -fsSL https://pyenv.run)` and `pyenv install` leave: a python in ~/.pyenv."""
    path = os.path.join(home, PYENV_PY)
    os.makedirs(os.path.dirname(path))
    with open(path, 'w') as fh:
        fh.write(f'#!/bin/sh\nexec {sys.executable} "$@"\n')
    os.chmod(path, 0o755)
    return path


class LaptopTest(unittest.TestCase):
    def setUp(self):
        self.home = isolate_home(self)
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.shell = setup_shell.SetupShell(self.root, consent=lambda *a: True)
        self.addCleanup(self.shell.close)

    def test_a_pyenv_python_installed_during_setup_and_used_after_is_refused(self):
        planted = _plant(self.home)
        _, err = self.shell.call('run', {'argv': ['bash', '-c', f'~/{PYENV_PY} -c pass']})
        self.assertFalse(err)
        got = runtime_audit.audit(self.shell.machine, self.shell.log, self.shell.had)
        self.assertEqual(got, runtime_audit.MESSAGE.format(path=os.path.realpath(planted)))
        self.assertIn("Varic installs runtimes from the repo's own files", got)

    @unittest.skipUnless(os.path.isdir('/proc/self'), 'no /proc here')
    def test_a_busy_machine_does_not_hide_it(self):
        # The probe's output is kept from its end: 250 processes once pushed the command's
        # own path out of it, and the audit said nothing (CI's box).
        import subprocess

        busy = [subprocess.Popen(['sleep', '60']) for _ in range(250)]
        for p in busy:
            self.addCleanup(p.wait)
            self.addCleanup(p.kill)
        planted = _plant(self.home)
        self.shell.call('run', {'argv': ['bash', '-c', f'~/{PYENV_PY} -c pass']})
        got = runtime_audit.audit(self.shell.machine, self.shell.log, self.shell.had)
        self.assertEqual(got, runtime_audit.MESSAGE.format(path=os.path.realpath(planted)))

    def test_a_venv_made_from_it(self):
        planted = _plant(self.home)
        # `python -m venv .venv` from a pyenv python: .venv/bin/python links to it.
        os.makedirs(os.path.join(self.root, '.venv/bin'))
        os.symlink(planted, os.path.join(self.root, '.venv/bin/python'))
        self.shell.call('run', {'argv': ['.venv/bin/python', '-c', 'pass']})
        got = runtime_audit.audit(self.shell.machine, self.shell.log, self.shell.had)
        self.assertIn('.pyenv/versions/3.9.5', got)

    def test_the_persons_own_version_manager_and_the_system_python_are_not(self):
        _plant(self.home)
        shell = setup_shell.SetupShell(self.root, consent=lambda *a: True)
        self.addCleanup(shell.close)
        shell.call('run', {'argv': [os.path.join(self.home, PYENV_PY), '-c', 'pass']})
        shell.call('run', {'argv': ['python3', '-c', 'pass']})
        self.assertEqual(runtime_audit.audit(shell.machine, shell.log, shell.had), '')


class RunEndsBlockedTest(_Harness, unittest.TestCase):
    def test_the_outcome_is_blocked_and_never_challenged(self):
        prompts = []

        def script(s, prompt):
            prompts.append(prompt)
            if len(prompts) == 1:
                py = _plant(os.environ['HOME'])
                s.shell.call('run', {'argv': [py, '-c', 'open("ready.txt", "w").write("x")']})
            return ('# How to run\n\nsteps\n\n```setup-result\n'
                    '{"end_check": [{"kind": "file_exists", "path": "ready.txt"}]}\n```')  # fmt: skip

        conv = self._conv(script)
        self._start(conv)
        conv.answer(self._wait('needs_you')['ask']['id'], 'yes')
        out = self._wait('done')['outcome']
        self.assertFalse(out['verified'])
        self.assertFalse(out['partial'])
        self.assertIn('setup used a runtime it installed itself', out['blocked_by'])
        self.assertEqual(len(prompts), 1, prompts[1:])


@unittest.skipUnless(_live_runtime(), 'no docker/podman with alpine:3 here')
class CageTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        rt = _live_runtime()
        patch = mock.patch.dict(os.environ, {**_ENV, flag.RUNTIME_ENV: rt})
        patch.start()
        self.addCleanup(patch.stop)
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        open(os.path.join(d, 'f'), 'w').close()
        self.machine = setup_cage.CageMachine(
            d,
            image='alpine:3',
            name=f'varic-audit-{os.getpid()}',
            runtime=container.Runtime(bin=rt),
        )
        self.addCleanup(self.machine.close)
        self.shell = setup_shell.SetupShell(machine=self.machine, consent=lambda *a: True)

    def test_a_python_on_the_home_tmpfs_is_refused_by_argv_and_by_process(self):
        home = container.HOME_DIR
        plant = (f'mkdir -p {home}/.pyenv/versions/3.9.5/bin && '
                 f'cp /bin/busybox {home}/.pyenv/versions/3.9.5/bin/python')  # fmt: skip
        self.assertEqual(
            self.machine.run(['sh', '-c', plant], cwd='/work/app', timeout_s=60)['exit_code'], 0
        )
        self.shell.call('run', {'argv': ['bash', '-c', f'{home}/{PYENV_PY} true']})
        self.shell.log[:] = [{'argv': [f'{home}/{PYENV_PY}', 'sleep', '30'], 'background': 'app'}]
        got = runtime_audit.audit(self.machine, self.shell.log, self.shell.had)
        self.assertIn(f'{home}/.pyenv/versions/3.9.5/bin/python', got)
        # A live process alone is found too: nothing in the log names it. The planted
        # `python3.9` is musl's loader, so the process's executable is that file.
        py = f'{home}/.pyenv/versions/3.9.5/bin/python3.9'
        self.machine.run(['sh', '-c', f'cp /lib/ld-musl-* {py}'], cwd='/work/app', timeout_s=60)
        self.machine.start([py, '/bin/busybox', 'sleep', '30'], cwd='/work/app')
        time.sleep(1)
        self.assertIn('.pyenv', runtime_audit.audit(self.machine, [], frozenset()))

    def test_the_images_own_interpreters_and_an_app_built_under_home_are_not(self):
        app = f'{container.EXEC_TMP}/go-build1/exe/main'
        self.machine.run(['sh', '-c', f'mkdir -p {app[:-5]} && cp /lib/ld-musl-* {app}'],
                         cwd='/work/app', timeout_s=60)  # fmt: skip
        self.machine.start([app, '/bin/busybox', 'sleep', '30'], cwd='/work/app')
        time.sleep(1)
        self.shell.call('run', {'argv': ['sh', '-c', 'true']})
        self.assertEqual(runtime_audit.audit(self.machine, self.shell.log, self.shell.had), '')


if __name__ == '__main__':
    unittest.main()
