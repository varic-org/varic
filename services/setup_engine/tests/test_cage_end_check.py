"""A box's end check asks the app where the app runs: inside the container.

Real box, 2026-09-27: vite answered 200 on 5173 inside the container, the container published
no port, and `http_ok` was asked from the HOST -- which got a refused connection every time,
waited its sixty seconds and told the person "The app didn't come up within 60s." No setup
could ever pass on a box. The desktop asks its own localhost because the commands ran there;
the cage now asks inside the container for the same reason, and a probe that cannot run at
all is the box's fault, never the project's.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_cage_end_check -v
"""

from __future__ import annotations

import http.server
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

from setup_core import flag, predicates
from setup_engine import agent as setup_agent
from setup_engine import cage as setup_cage
from setup_engine import container
from setup_engine.home_harness import isolate_home
from setup_engine.tests.cage_shim import exec_through_run

CHECK = [{'kind': 'http_ok', 'url': 'http://localhost:5173/', 'status': 200, 'contains': 'todo'}]


def _done(code=0, out='', err=''):
    return subprocess.CompletedProcess([], code, stdout=out, stderr=err)


def _judge(machine):
    return setup_agent._judge({'end_check': CHECK}, [], '/unused', lambda e: None, machine, 0)


class EndCheckInsideTheCageTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        self.checkout = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.checkout, True)
        patch = mock.patch.dict(os.environ, {flag.ENABLED_ENV: '1'})
        patch.start()
        self.addCleanup(patch.stop)
        self.machine = setup_cage.CageMachine(
            self.checkout,
            image='node:22',
            name='varic-setup-4-42',
            runtime=container.Runtime('docker'),
        )
        # The host must never be the one asking: on a box it cannot reach the container.
        host = mock.patch.object(predicates, '_fetch', side_effect=AssertionError('asked the host'))
        host.start()
        self.addCleanup(host.stop)

    def _run(self, *answers):
        with mock.patch.object(setup_cage.subprocess, 'run', side_effect=list(answers)) as run:
            return _judge(self.machine), run

    def test_an_app_answering_inside_the_container_passes(self):
        (passed, details), run = self._run(_done(out='200\n<title>todo app</title>'))
        self.assertTrue(passed, details)
        argv = run.call_args.args[0]
        self.assertEqual(argv[:3], ['docker', 'exec', 'varic-setup-4-42'])
        self.assertIn('http://localhost:5173/', argv)

    def test_an_app_that_is_not_up_is_the_projects_miss_said_plainly(self):
        (passed, details), _ = self._run(_done(out='000\n'))
        self.assertFalse(passed)
        self.assertIn('did not answer', details[0]['detail'])

    def test_the_wrong_page_is_still_a_miss(self):
        (passed, details), _ = self._run(_done(out='200\n<h1>Welcome to nginx</h1>'))
        self.assertFalse(passed)
        self.assertIn('does not contain', details[0]['detail'])

    def test_an_image_with_nothing_to_ask_with_is_the_boxs_fault(self):
        with self.assertRaises(setup_cage.BoxFault) as caught:
            self._run(_done(97, out='none of curl, node or python3 is in this image\n'))
        self.assertIn('curl, node or python3', str(caught.exception))

    def test_a_container_that_is_gone_is_the_boxs_fault(self):
        with self.assertRaises(setup_cage.BoxFault):
            self._run(_done(1, err='Error: No such container: varic-setup-4-42'))

    def test_the_desktop_still_asks_its_own_machine(self):
        with mock.patch.object(predicates, '_fetch', return_value=(200, 'todo')) as host:
            passed, _ = _judge(None)
        self.assertTrue(passed)
        host.assert_called_once()


TESTS = [{'kind': 'cmd_exit_zero', 'argv': ['python3', '-m', 'unittest']}]


class CommandCheckInsideTheCageTest(unittest.TestCase):
    """Real box, 2026-10-03: a library with no server could never finish setup -- every check
    but `http_ok` was refused on the cage plane. A command asked INSIDE the container is asked
    of the machine the commands ran on, so it is a verdict; only the host answering is not."""

    def setUp(self):
        isolate_home(self)
        self.checkout = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.checkout, True)
        patch = mock.patch.dict(os.environ, {flag.ENABLED_ENV: '1'})
        patch.start()
        self.addCleanup(patch.stop)
        self.machine = setup_cage.CageMachine(
            self.checkout,
            image='python:3.12',
            name='varic-setup-4-42',
            runtime=container.Runtime('docker'),
        )
        self.machine._started = True

    def _judge(self, checks, *answers):
        with (
            mock.patch.object(setup_cage.subprocess, 'run', side_effect=list(answers)) as run,
            exec_through_run(),
        ):
            out = setup_agent._judge(
                {'end_check': checks}, [], self.checkout, lambda e: None, self.machine, 0
            )
        return out, run

    def test_a_test_command_passing_inside_the_container_passes(self):
        (passed, details), run = self._judge(TESTS, _done(0, out='OK'))
        self.assertTrue(passed, details)
        run.assert_called_once()
        argv = run.call_args.args[0]
        self.assertEqual(argv[:2], ['docker', 'exec'])
        self.assertIn('varic-setup-4-42', argv)
        self.assertEqual(argv[-3:], ['python3', '-m', 'unittest'])

    def test_a_failing_test_command_is_the_projects_miss(self):
        (passed, details), _ = self._judge(TESTS, _done(1, out='FAILED (failures=1)'))
        self.assertFalse(passed)
        self.assertIn('exited 1', details[0]['detail'])

    def test_a_command_the_wall_would_ask_about_is_still_refused(self):
        (passed, details), run = self._judge(
            [{'kind': 'cmd_exit_zero', 'argv': ['rm', '-rf', '/']}]
        )
        self.assertFalse(passed)
        run.assert_not_called()
        self.assertIn('will not run this check', details[0]['detail'])

    def test_a_file_or_port_check_is_still_refused_by_name(self):
        (passed, details), run = self._judge([{'kind': 'file_exists', 'path': 'out.txt'}])
        self.assertFalse(passed)
        run.assert_not_called()
        self.assertIn('file_exists', details[0]['detail'])


class _Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        if self.path == '/login':
            self.send_response(302)
            self.send_header('Location', '/elsewhere')
            self.end_headers()
            return
        body = b'<title>todo app</title>'
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class TheProbeScriptTest(unittest.TestCase):
    """The shell the container runs, run here for real against a real server -- once with curl
    and once with only python3 on PATH, the two ways an image answers."""

    def setUp(self):
        isolate_home(self)

    @classmethod
    def setUpClass(cls):
        cls.server = http.server.HTTPServer(('127.0.0.1', 0), _Page)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f'http://127.0.0.1:{cls.server.server_port}'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def _probe(self, url, env=None):
        argv = container.probe_argv('unused', 'unused', url, 5)[3:]
        return subprocess.run(argv, capture_output=True, text=True, env=env, timeout=30)

    def _python_only(self):
        bin_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, bin_dir, True)
        for tool in ('sh', 'head', 'rm'):
            os.symlink(shutil.which(tool), os.path.join(bin_dir, tool))
        os.symlink(sys.executable, os.path.join(bin_dir, 'python3'))
        return {'PATH': bin_dir}

    @unittest.skipUnless(shutil.which('curl'), 'curl')
    def test_curl_reports_status_and_body(self):
        done = self._probe(self.url + '/')
        self.assertEqual(done.stdout.split('\n', 1), ['200', '<title>todo app</title>'])

    def test_python_alone_reports_status_and_body(self):
        done = self._probe(self.url + '/', self._python_only())
        self.assertEqual(done.stdout.split('\n', 1), ['200', '<title>todo app</title>'])

    def test_a_redirect_is_reported_not_followed(self):
        self.assertEqual(self._probe(self.url + '/login', self._python_only()).stdout[:3], '302')

    def test_nothing_listening_is_000(self):
        with socket_closed_port() as port:
            done = self._probe(f'http://127.0.0.1:{port}/', self._python_only())
        self.assertEqual(done.stdout.strip(), '000')

    def test_no_tool_at_all_exits_with_the_reason(self):
        env = self._python_only()
        os.remove(os.path.join(env['PATH'], 'python3'))
        done = self._probe(self.url + '/', env)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('curl, node or python3', done.stdout)


class socket_closed_port:  # noqa: N801
    def __enter__(self):
        import socket

        s = socket.socket()
        s.bind(('127.0.0.1', 0))
        self.port = s.getsockname()[1]
        s.close()
        return self.port

    def __exit__(self, *a):
        return False


if __name__ == '__main__':
    unittest.main()
