"""Code split across argv items after `-c` / `-e` (2026-12-17): a live setup sent
`manage.py shell -c from django.test import Client; ...` as many items three times and the
step's tries ran out. Caught before it runs, without spending a try; legal positional
arguments after the code are left alone.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_split_code -v
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from types import SimpleNamespace

from setup_engine import shell_checks, split_code
from setup_engine.home_harness import isolate_home
from setup_engine.shell import SetupShell

LIVE = [
    'docker', 'compose', 'run', '-T', '--rm', 'django', 'python3', 'manage.py', 'shell', '-c',
    'from', 'django.test', 'import', 'Client;', 'import', 'os;', "c=Client(HTTP_HOST='x');",
    "print(c.get('/').status_code)",
]  # fmt: skip

SPLIT = [
    LIVE,
    ['python3', '-c', 'from', 'os', 'import', 'path'],
    ['python3', '-c', 'import', 'os;', 'print(os.getcwd())'],
    ['bash', '-lc', 'cd', 'app', '&&', 'ls'],
    ['sh', '-c', 'cd /app;', 'ls'],
    ['node', '-e', 'console.log(1);', 'process.exit(0)'],
    ['ruby', '-e', 'puts', '"hi"'],
    ['psql', '-U', 'app', '-c', 'select', '1'],
    ['psql', '-c', 'SELECT', 'count(*)', 'FROM', 'users;'],
    ['env', 'X=1', 'python', '-c', 'x', '=', 'f(1)'],
]

LEGAL = [
    ['python3', '-c', 'import sys; print(sys.argv)', 'a', 'b'],
    ['sh', '-c', 'echo "$0 $1"', 'sh', 'file.txt'],
    ['bash', '-c', 'exec "$@"', '_', 'npm', 'start'],
    ['node', '-e', 'console.log(process.argv)', 'one'],
    ['psql', '-c', 'select 1', 'mydb'],
    ['python3', 'manage.py', 'shell', '-c', 'print(1)', '--settings', 'app.settings'],
    ['python3', 'script.py', '-c', 'from', 'x;'],
    ['perl', '-e', 'print 1', '-e', 'print 2'],
    ['python3', '-m', 'pip', 'install', '-c', 'constraints.txt', 'x'],
    ['docker', 'run', '-e', 'A=1;', 'img'],
    ['python3', '-c', 'print(1)'],
]


class BeforeTest(unittest.TestCase):
    def test_split_code_is_caught(self):
        for argv in SPLIT:
            with self.subTest(argv=argv):
                self.assertIn('must be ONE argv item', split_code.before(argv))

    def test_legal_arguments_after_the_code_pass(self):
        for argv in LEGAL:
            with self.subTest(argv=argv):
                self.assertEqual(split_code.before(argv), '')

    def test_the_fix_is_the_same_command_with_the_code_joined(self):
        said = split_code.before(LIVE)
        self.assertIn('you passed 8 items', said)
        fixed = json.loads(said.split('Resend it as ', 1)[1].rstrip('.'))
        self.assertEqual(fixed[:10], LIVE[:10])
        self.assertEqual(len(fixed), 11)
        self.assertTrue(fixed[10].startswith('from django.test import Client; import os;'))
        compile(fixed[10], '<c>', 'exec')


class ShellTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)

    def test_not_run_and_no_try_spent(self):
        shell = SetupShell(self.root, consent=lambda *a: self.fail('asked'))
        for _ in range(5):
            text, is_error = shell.call('run', {'argv': SPLIT[1]})
            self.assertTrue(is_error)
            self.assertIn('does not count as a try', text)
        self.assertEqual(shell._calls, 0)
        self.assertEqual(shell.log, [])

    def test_empty_argv_still_refused(self):
        text, is_error = SetupShell(self.root).call('run', {'argv': []})
        self.assertTrue(is_error)
        self.assertIn('non-empty list', text)


class AfterTest(unittest.TestCase):
    ERR = 'manage.py shell: error: unrecognized arguments: django.test import Client;'

    def _after(self, argv, output, code=2):
        shell = SimpleNamespace(budget=None)
        return shell_checks.after(shell, argv, {'exit_code': code, 'output': output})[0]

    def test_a_run_that_got_through_is_told_the_fix(self):
        argv = ['python3', 'manage.py', 'shell', '-c', 'print(1)', 'x']
        self.assertIn('must be ONE argv item', self._after(argv, self.ERR))

    def test_no_hint_without_the_error_or_without_split_code(self):
        self.assertEqual(self._after(['python3', '-c', 'print(1)', 'x'], 'Traceback'), '')
        self.assertEqual(self._after(['python3', 'manage.py', 'migrate'], self.ERR), '')
        self.assertEqual(self._after(['python3', '-c', 'a', 'b'], self.ERR, code=0), '')


if __name__ == '__main__':
    unittest.main()
