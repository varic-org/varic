import sys
import tempfile
import threading
import time
import unittest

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

    def test_its_timeout_ends_it(self):
        started = time.monotonic()
        out = self.run_it(SLEEP, timeout_s=2)
        self.assertLess(time.monotonic() - started, 20)
        self.assertTrue(out['ended'].startswith('timed out'))

    def test_stop_ends_it(self):
        stop = threading.Event()
        threading.Timer(1, stop.set).start()
        out = self.run_it(SLEEP, cancel=stop)
        self.assertEqual(out['ended'], 'was stopped')


if __name__ == '__main__':
    unittest.main()
