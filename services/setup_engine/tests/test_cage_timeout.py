"""A cage command that times out is ended inside the container, not only its `exec` client.

The live test runs a real container (docker or podman with `alpine:3`); it is skipped, and says
so, where there is none.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_cage_timeout -v
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from setup_core import flag
from setup_engine import cage as setup_cage
from setup_engine import container
from setup_engine.home_harness import isolate_module_home

setUpModule = isolate_module_home
_ENV = {flag.ENABLED_ENV: '1', flag.NETWORK_ENV: '', flag.PROXY_ENV: '', flag.OCI_RUNTIME_ENV: ''}


def _cage(checkout, rt='docker', image='alpine:3'):
    return setup_cage.CageMachine(
        checkout, image=image, name=f'varic-setup-t{os.getpid()}', runtime=container.Runtime(bin=rt)
    )


def _times_out(calls):
    """The host's `exec` client ran past its limit: what `proc.run_once` then returns."""

    def run_once(argv, **kw):
        calls.append(argv)
        return {'exit_code': -15, 'timed_out': True, 'output': '', 'stalled': ''}

    return mock.patch.object(setup_cage.proc, 'run_once', run_once)


class TimeoutKillsTheMarkedCommandTest(unittest.TestCase):
    def test_the_marked_command_is_killed_and_the_kill_is_confirmed(self):
        calls = []

        def fake(argv, **kw):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0, stdout='0\n', stderr='')

        with mock.patch.dict(os.environ, _ENV), tempfile.TemporaryDirectory() as d:
            m = _cage(d)
            m._started = True
            with _times_out(calls), mock.patch.object(setup_cage.subprocess, 'run', fake):
                out = m.run(['sleep', '300'], cwd='/work/app', timeout_s=1)
        mark = next(a.partition('=')[2] for a in calls[0] if a.startswith(f'{container.FG_MARK}='))
        self.assertEqual(calls[1], container.kill_argv('docker', m.name, mark))
        self.assertTrue(out['timed_out'])
        self.assertIn('it was ended', out['output'])

    def test_a_survivor_is_said(self):
        def fake(argv, **kw):
            return subprocess.CompletedProcess(argv, 0, stdout='1\n', stderr='')

        with mock.patch.dict(os.environ, _ENV), tempfile.TemporaryDirectory() as d:
            m = _cage(d)
            m._started = True
            with _times_out([]), mock.patch.object(setup_cage.subprocess, 'run', fake):
                out = m.run(['sleep', '300'], cwd='/work/app', timeout_s=1)
        self.assertIn('could not be ended', out['output'])


class TimedOutIsNeverSuccessTest(unittest.TestCase):
    def test_an_exec_client_that_exits_0_when_ended_still_reports_a_failure(self):
        def run_once(argv, **kw):
            return {'exit_code': 0, 'timed_out': True, 'output': '', 'stalled': ''}

        def fake(argv, **kw):
            return subprocess.CompletedProcess(argv, 0, stdout='0\n', stderr='')

        with mock.patch.dict(os.environ, _ENV), tempfile.TemporaryDirectory() as d:
            m = _cage(d)
            m._started = True
            with (
                mock.patch.object(setup_cage.proc, 'run_once', run_once),
                mock.patch.object(setup_cage.subprocess, 'run', fake),
            ):
                out = m.run(
                    ['pip', 'install', '-r', 'requirements.txt'], cwd='/work/app', timeout_s=1
                )
        self.assertEqual(out['exit_code'], setup_cage.TIMED_OUT_EXIT)


def _live_runtime() -> str:
    for rt in ('docker', 'podman'):
        if shutil.which(rt):
            ok = subprocess.run([rt, 'image', 'inspect', 'alpine:3'], capture_output=True)
            if ok.returncode == 0:
                return rt
    return ''


@unittest.skipUnless(_live_runtime(), 'no docker/podman with alpine:3 here')
class LiveTimeoutTest(unittest.TestCase):
    def test_a_timed_out_command_is_gone_from_the_container(self):
        rt = _live_runtime()
        with mock.patch.dict(os.environ, {**_ENV, flag.RUNTIME_ENV: rt}):
            d = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, d, True)
            with open(os.path.join(d, 'f'), 'w') as fh:
                fh.write('x')
            m = _cage(d, rt)
            self.addCleanup(m.close)
            out = m.run(['sh', '-c', 'sleep 300 & sleep 301'], cwd='/work/app', timeout_s=3)
            self.assertTrue(out['timed_out'])
            self.assertIn('it was ended', out['output'])
            ps = subprocess.run(
                [rt, 'exec', m.name, 'ps', '-o', 'args'], capture_output=True, text=True
            )
            self.assertNotIn('sleep 30', ps.stdout)


if __name__ == '__main__':
    unittest.main()
