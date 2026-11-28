import os
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from agents_core import background

SLEEP = f'"{sys.executable}" -c "import time; time.sleep(30)"'


class BackgroundTests(unittest.TestCase):
    def run_it(self, command, timeout_s=60, cancel=None):
        return background.run(command, tempfile.mkdtemp(), None, writable=True, timeout_s=timeout_s,
                              cancel=cancel or threading.Event())  # fmt: skip

    def test_its_exit_code_and_output_come_back(self):
        out = self.run_it(f'"{sys.executable}" -c "print(\'1 failed\'); raise SystemExit(3)"')
        self.assertEqual((out['exit'], out['ended']), (3, 'finished'))
        self.assertIn('1 failed', out['output'])

    def test_long_output_says_how_much_of_it_is_shown(self):
        out = self.run_it(f'"{sys.executable}" -c "import sys; sys.stdout.write(\'x\' * 20000)"')
        self.assertTrue(out['output'].startswith('[last 8000 of 20000 chars]\n'))
        self.assertEqual(len(out['output'].split('\n', 1)[1]), 8000)

    def test_short_output_comes_back_as_it_is(self):
        out = self.run_it(f'"{sys.executable}" -c "print(\'ok\')"')
        self.assertEqual(out['output'].strip(), 'ok')

    def test_its_timeout_ends_it(self):
        started = time.monotonic()
        out = self.run_it(SLEEP, timeout_s=2)
        self.assertLess(time.monotonic() - started, 20)
        self.assertTrue(out['ended'].startswith('timed out'))

    def test_on_the_host_it_never_sees_the_box_agent_s_token(self):
        show = f'"{sys.executable}" -c "import os; print(os.environ.get(\'VARIC_HOST_TOKEN\'))"'
        with patch.dict(os.environ, {'VARIC_HOST_TOKEN': 'vht_secret'}):
            out = self.run_it(show)
        self.assertEqual(out['output'].strip(), 'None')

    def test_a_comma_in_the_folder_reaches_docker_as_one_path(self):
        from agents_core.tests.test_agents_sandbox import Rt, mounts

        with patch.object(background.subprocess, 'Popen', side_effect=OSError) as popen:
            with self.assertRaises(OSError):
                background.run('ls', r'C:\w\a,b', Rt(), writable=False, timeout_s=60,
                               cancel=threading.Event())  # fmt: skip
        self.assertIn(['type=bind', r'source=C:\w\a,b', 'target=/work/app', 'readonly'],
                      mounts(popen.call_args.args[0]))  # fmt: skip

    def test_stop_ends_it(self):
        stop = threading.Event()
        threading.Timer(1, stop.set).start()
        out = self.run_it(SLEEP, cancel=stop)
        self.assertEqual(out['ended'], 'was stopped')


if __name__ == '__main__':
    unittest.main()
