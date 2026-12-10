"""Paths as the person and the agent meet them (e2e final round, items 12 and 16).

A read row names the repository-relative file, never the temp copy's path; the runbook never
tells a teammate to `cd` into that copy; the cage's `/work/app` reads as the project; and a box
that runs every command in a cage never logs that laptop commands run unsandboxed.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_paths_shown -v
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

from llm_core import tools
from setup_engine import local as setup_local
from setup_engine import verdict
from setup_engine.tests.test_conversation import _Harness


class ReadRowsTest(_Harness, unittest.TestCase):
    def test_a_read_names_the_file_relative_to_the_repository(self):
        conv = self._conv(lambda s, p: 'ok')
        ws = os.path.join(tempfile.gettempdir(), 'varic-setup-abcd1234')
        conv._ws = types.SimpleNamespace(path=ws)
        for shell_root, path in ((ws, f'{ws}/src/settings/base.py'),
                                 ('/work/app', '/work/app/src/settings/base.py'),
                                 (ws, os.path.realpath(ws) + '/src/settings/base.py')):  # fmt: skip
            conv.shell = types.SimpleNamespace(root=shell_root)
            self.events.clear()
            conv._status('read_file', {'path': path})
            ids = [e['id'] for e in self.events if e['event'] == 'step_finished']
            self.assertEqual(ids, ['read src/settings/base.py'], path)


class RunbookTest(unittest.TestCase):
    def test_the_temp_copy_is_the_repository_root(self):
        got = verdict.untemp('cd /path/to/varic-setup-s6ilnbnf\n'
                             'cat /private/var/folders/x/T/varic-setup-ab_c1234/go.mod\n'
                             'docker network varic-setup-cage')  # fmt: skip
        self.assertEqual(
            got, 'cd <repo-root>\ncat <repo-root>/go.mod\ndocker network varic-setup-cage'
        )


class CageAliasTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(os.path.join(self.root, 'src'))
        with open(os.path.join(self.root, 'src', 'app.py'), 'w') as fh:
            fh.write('print(1)\n')

    def test_work_app_reads_as_the_project_only_where_registered(self):
        self.assertIn('[error]', tools.read_file('/work/app/src/app.py', project_root=self.root))
        tools.ALIASES[self.root] = '/work/app'
        self.addCleanup(tools.ALIASES.pop, self.root, None)
        self.assertEqual(
            tools.read_file('/work/app/src/app.py', project_root=self.root), 'print(1)\n'
        )
        self.assertIn('app.py', tools.list_files('/work/app', project_root=self.root))
        self.assertIn('app.py', tools.list_files('/work/app/src', project_root=self.root))
        self.assertIn('[error]', tools.read_file('/work/apple/x', project_root=self.root))


class UnsandboxedLogTest(unittest.TestCase):
    def test_never_on_import(self):
        code = ('import logging, sys; logging.basicConfig(level=logging.INFO, stream=sys.stdout)\n'
                'from setup_core import sandbox; sandbox.available = lambda: False\n'
                'import setup_engine.local\n')  # fmt: skip
        env = {**os.environ, 'PYTHONPATH': os.pathsep.join(sys.path)}
        got = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, env=env)
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertNotIn('sandbox-exec', got.stdout + got.stderr)

    def test_said_once_by_a_machine_on_this_laptop(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        with (
            mock.patch.object(setup_local, '_said', []),
            mock.patch.object(setup_local.LocalMachine, 'sandboxed', False),
            self.assertLogs(setup_local.log, logging.INFO) as said,
        ):
            setup_local.LocalMachine(d).close()
            setup_local.LocalMachine(d).close()
        self.assertEqual(said.output, [f'INFO:{setup_local.log.name}:{setup_local.UNSANDBOXED}'])


if __name__ == '__main__':
    unittest.main()
