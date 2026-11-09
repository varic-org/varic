"""The desktop server's data folder: owner-only, and one server at a time.

    infra/scripts/backend_tests_sqlite.sh core.tests.test_desktop_data_dir

`config/gunicorn_desktop.py` is gunicorn's config file, so it is loaded here by path with
the two variables it reads at import; the process umask it sets is put back after each test.
"""

import fcntl
import importlib
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
from unittest import mock

from django.test import SimpleTestCase, tag


def _mode(path):
    return stat.S_IMODE(os.lstat(path).st_mode)


@tag('desktop')
class DataDir(SimpleTestCase):
    def setUp(self):
        self.addCleanup(os.umask, os.umask(0o022))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = os.path.join(tmp.name, 'data')
        env = mock.patch.dict(os.environ, {'VARIC_PORT': '1', 'VARIC_DATA_DIR': self.data})
        env.start()
        self.addCleanup(env.stop)
        self.conf = importlib.reload(importlib.import_module('config.gunicorn_desktop'))
        self.addCleanup(self._release)

    def _release(self):
        if self.conf._data_dir_lock is not None:
            self.conf._data_dir_lock.close()
            self.conf._data_dir_lock = None

    def _held_by(self, master_pid):
        """Another holder of the lock, as a dead master's worker would be."""
        os.makedirs(self.data, exist_ok=True)
        handle = open(os.path.join(self.data, 'server.lock'), 'a+')  # noqa: SIM115
        self.addCleanup(handle.close)
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        handle.write(f'{master_pid}\n4242\n')
        handle.flush()
        return handle

    def _dead_pid(self):
        child = subprocess.Popen([sys.executable, '-c', 'pass'])
        child.wait()
        return child.pid

    def test_a_new_folder_and_everything_written_in_it_is_owner_only(self):
        self.conf.on_starting(None)
        with open(os.path.join(self.data, 'made-by-the-server'), 'w'):
            pass
        os.makedirs(os.path.join(self.data, 'joblogs', '1'))
        self.assertEqual(_mode(self.data), 0o700)
        self.assertEqual(_mode(os.path.join(self.data, 'server.lock')), 0o600)
        self.assertEqual(_mode(os.path.join(self.data, 'made-by-the-server')), 0o600)
        self.assertEqual(_mode(os.path.join(self.data, 'joblogs', '1')), 0o700)

    def test_a_folder_made_readable_by_an_older_install_is_tightened_at_start(self):
        os.makedirs(os.path.join(self.data, 'joblogs'), mode=0o755)
        os.chmod(self.data, 0o755)
        loose = [os.path.join(self.data, n) for n in ('varic.sqlite3', 'varic.sqlite3-wal')]
        loose.append(os.path.join(self.data, 'joblogs', '7.log'))
        for path in loose:
            with open(path, 'w'):
                pass
            os.chmod(path, 0o644)
        outside = os.path.join(os.path.dirname(self.data), 'outside')
        with open(outside, 'w'):
            pass
        os.chmod(outside, 0o644)
        os.symlink(outside, os.path.join(self.data, 'link'))
        self.conf.on_starting(None)
        self.assertEqual(_mode(self.data), 0o700)
        self.assertEqual(_mode(os.path.join(self.data, 'joblogs')), 0o700)
        self.assertEqual([_mode(p) for p in loose], [0o600] * 3)
        self.assertEqual(_mode(outside), 0o644)

    def test_a_second_server_is_refused_at_once_while_the_first_is_alive(self):
        self._held_by(os.getpid())
        started = time.monotonic()
        with mock.patch.object(sys, 'stderr') as err, self.assertRaises(SystemExit) as stop:
            self.conf.on_starting(None)
        self.assertEqual(stop.exception.code, 1)
        self.assertLess(time.monotonic() - started, 1)
        self.assertIn('already running', err.write.call_args[0][0])

    def test_a_start_waits_for_a_dead_servers_worker_to_let_go(self):
        holder = self._held_by(self._dead_pid())
        threading.Timer(0.4, holder.close).start()
        self.conf.on_starting(None)
        with open(os.path.join(self.data, 'server.lock')) as lock:
            self.assertEqual(lock.read().split(), [str(os.getpid())])

    def test_a_worker_that_never_lets_go_is_named_in_the_refusal(self):
        self._held_by(self._dead_pid())
        with (
            mock.patch.object(self.conf, 'ORPHAN_WAIT_SECONDS', 0.3),
            mock.patch.object(sys, 'stderr') as err,
            self.assertRaises(SystemExit) as stop,
        ):
            self.conf.on_starting(None)
        self.assertEqual(stop.exception.code, 1)
        self.assertIn('process 4242', err.write.call_args[0][0])
        self.assertIn('End that process, then start again', err.write.call_args[0][0])
