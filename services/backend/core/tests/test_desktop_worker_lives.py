"""The desktop's one worker is never killed for being quiet.

    infra/scripts/backend_tests_sqlite.sh core.tests.test_desktop_worker_lives

Why: `config/gunicorn_desktop.py`, at `timeout`. A laptop that sleeps longer than gunicorn's
worker timeout wakes to a master that sees a silent worker and replaces it; everything held
in the worker's memory goes with it (`devtools/team_link.py`, the scheduler, a chat in flight).
"""

import importlib
import inspect
import os
from unittest import mock

from django.test import SimpleTestCase, tag


@tag('desktop')
class TheWorkerLives(SimpleTestCase):
    def setUp(self):
        self.addCleanup(os.umask, os.umask(0o022))
        with mock.patch.dict(os.environ, {'VARIC_PORT': '1', 'VARIC_DATA_DIR': '/nonexistent'}):
            self.conf = importlib.reload(importlib.import_module('config.gunicorn_desktop'))

    def test_a_quiet_worker_is_never_timed_out(self):
        from gunicorn import arbiter

        self.assertEqual(self.conf.timeout, 0)
        # 0 is "never" only while the master's check reads it that way.
        self.assertIn('if not self.timeout:\n            return', inspect.getsource(arbiter))

    def test_a_worker_that_is_replaced_anyway_is_said_in_the_log_the_app_reads(self):
        # The app hands the team passes back when it reads this line (`apps/desktop/lib/
        # teampass.js`, `WORKER_BOOT`). If gunicorn rewords it, that stops silently.
        from gunicorn import arbiter

        self.assertIn('Booting worker with pid', inspect.getsource(arbiter))
        self.assertNotIn(getattr(self.conf, 'loglevel', 'info'), ('warning', 'error', 'critical'))
