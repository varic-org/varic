"""macOS: the desktop server restarts itself once with the fork-safety switch set.

    infra/scripts/backend_tests_sqlite.sh core.tests.test_desktop_fork_safety

Why it must: `config/gunicorn_desktop.py`'s docstring. What is pinned here runs on any
platform (the platform and `execve` are passed in); that a real worker then survives an
outbound request is `infra/scripts/e2e_desktop_backend.py`'s step 5b, on a Mac only.
"""

import importlib
import inspect
import os
import sys
from unittest import mock

from django.test import SimpleTestCase, tag


@tag('desktop')
class ForkSafety(SimpleTestCase):
    def setUp(self):
        self.addCleanup(os.umask, os.umask(0o022))
        with mock.patch.dict(os.environ, {'VARIC_PORT': '1', 'VARIC_DATA_DIR': '/nonexistent'}):
            self.conf = importlib.reload(importlib.import_module('config.gunicorn_desktop'))
        self.calls = []

    def run_it(self, platform, environ):
        self.conf._exec_fork_safe(platform, environ, lambda *call: self.calls.append(call))

    def test_on_macos_it_starts_again_with_the_switch_and_everything_else_as_it_was(self):
        self.run_it('darwin', {'VARIC_PORT': '9', 'PATH': '/usr/bin'})
        ((path, argv, env),) = self.calls
        self.assertEqual(path, sys.executable)
        self.assertEqual(argv, [sys.executable, *sys.orig_argv[1:]])
        self.assertEqual(
            env,
            {'VARIC_PORT': '9', 'PATH': '/usr/bin', 'OBJC_DISABLE_INITIALIZE_FORK_SAFETY': 'YES'},
        )

    def test_once_only_and_never_off_macos(self):
        self.run_it('darwin', {'OBJC_DISABLE_INITIALIZE_FORK_SAFETY': 'YES'})
        self.run_it('linux', {})
        self.assertEqual(self.calls, [])

    def test_a_switch_set_to_anything_else_is_repaired(self):
        self.run_it('darwin', {'OBJC_DISABLE_INITIALIZE_FORK_SAFETY': 'NO'})
        self.assertEqual(self.calls[0][2]['OBJC_DISABLE_INITIALIZE_FORK_SAFETY'], 'YES')

    def test_it_runs_when_gunicorn_loads_the_file_and_not_when_a_test_imports_it(self):
        # The guard is the module name gunicorn gives its config file. If gunicorn renames
        # it the restart silently stops happening, so the name is pinned to its source.
        from gunicorn.app import base

        self.assertIn("'__config__'", inspect.getsource(base))
        self.assertIn(
            "if __name__ == '__config__':\n    _exec_fork_safe()", inspect.getsource(self.conf)
        )

    def test_the_worker_forgets_the_two_secrets_before_it_starts_anything(self):
        environ = {'VARIC_INSTALL_SECRET': 's', 'VARIC_HOST_TOKEN': 't', 'VARIC_PORT': '9'}
        self.conf._forget_secrets(environ)
        self.assertEqual(environ, {'VARIC_PORT': '9'})
        source = inspect.getsource(self.conf.post_worker_init)
        self.assertLess(source.index('_forget_secrets()'), source.index('boot_sweep.run()'))
