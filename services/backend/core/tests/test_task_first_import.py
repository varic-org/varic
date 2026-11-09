"""Every task the boot sweep may re-drive must be runnable as the FIRST workflow code a
process touches.

At desktop boot, and in a hosted celery child that has not run a workflow yet, nothing has
imported `agentbuilder.run_builder`. The task modules themselves import cleanly; the cycle
that broke `resume_workflow_from_run` was in an import INSIDE the task body, which only a
process that starts with that task ever executes first. So each task's own imports are run
here, in source order, in a fresh interpreter.

    infra/scripts/backend_tests_sqlite.sh core.tests.test_task_first_import
"""

import os
import subprocess
import sys

from django.conf import settings
from django.test import SimpleTestCase, tag

from .. import boot_sweep

_PROBE = """
import ast, importlib, inspect, sys, textwrap
from config.celery import app
import django
django.setup()
app.loader.import_default_modules()
task = app.tasks[sys.argv[1]]
fn = inspect.unwrap(task.run)
module = importlib.import_module(fn.__module__)
tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
for node in sorted(ast.walk(tree), key=lambda n: getattr(n, "lineno", 0)):
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        exec(compile(ast.Module([node], []), fn.__module__, 'exec'), dict(vars(module)))
print('imported')
"""


@tag('desktop')
class LedgerTasksImportFirst(SimpleTestCase):
    def test_each_ledger_task_imports_first_in_a_fresh_interpreter(self):
        for name in sorted(boot_sweep.POLICY):
            with self.subTest(task=name):
                done = subprocess.run(
                    [sys.executable, '-c', _PROBE, name],
                    cwd=settings.BASE_DIR,
                    env=os.environ,
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
                self.assertEqual(done.returncode, 0, done.stderr[-1500:])
                self.assertIn('imported', done.stdout)
