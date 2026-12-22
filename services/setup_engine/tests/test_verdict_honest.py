"""The verdict says what is true now (R439 §6): a service that died makes a passing check partial;
a login check is a real check; the agent stopping its own server before Varic's check is sent
back; and "it's running" does not outlive a later message that took it down.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_verdict_honest -v
"""

from __future__ import annotations

import json
import os
import unittest

from setup_engine import agent as setup_agent
from setup_engine import verdict
from setup_engine.home_harness import isolate_home
from setup_engine.tests.test_conversation import _Harness


def _result(checks):
    return '# Run it\n\nsteps\n\n```setup-result\n' + json.dumps({'end_check': checks}) + '\n```'


READY = {'kind': 'file_exists', 'path': 'ready.txt'}


class WeakCheckTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_a_login_check_is_a_real_check(self):
        login = {
            'kind': 'login_ok',
            'login_url': 'http://localhost:8000/admin/login/',
            'then_url': 'http://localhost:8000/admin/',
            'contains': 'Site administration',
        }
        self.assertEqual(setup_agent.weak_check([login]), '')

    def test_a_test_run_is_the_evidence_for_a_project_with_no_server(self):
        tests = {'kind': 'cmd_exit_zero', 'argv': ['python3', '-m', 'unittest']}
        self.assertEqual(setup_agent.weak_check([tests]), '')
        self.assertIn('nothing in this check', setup_agent.weak_check([READY]))


class AppUrlTest(unittest.TestCase):
    def test_only_a_real_url_is_an_app_url(self):
        # A server-less run filled `app_url` with "none" and the card showed the word.
        for junk in ('none', 'n/a', '', '-', None, 'localhost:3000', 7):
            self.assertEqual(verdict.app_url(junk), '', junk)
        self.assertEqual(verdict.app_url(' http://localhost:3000 '), 'http://localhost:3000')
        self.assertEqual(verdict.app_url('https://x.dev/'), 'https://x.dev/')


class ExitedServiceTest(_Harness, unittest.TestCase):
    def test_a_backend_that_exited_with_an_error_makes_a_passing_check_partial(self):
        def script(s, prompt):
            if len(s.prompts) == 1:
                s.shell.call('run', {'argv': ['false'], 'background': True, 'name': 'backend'})
                # Dead before the verdict reads it, however slow the machine is.
                s.shell._services['backend'].proc.wait()
                s.shell.call('write_file', {'path': 'ready.txt', 'content': 'up'})
            # The corrections change nothing: it stays dead, and the verdict stays partial.
            return _result([READY])

        conv = self._conv(script)
        self._start(conv)
        out = self._wait('done')['outcome']
        self.assertFalse(out['verified'])
        self.assertTrue(out['partial'])
        self.assertIn('`false` exited', out['why_partial'])


class StoppedItsOwnServerTest(_Harness, unittest.TestCase):
    def test_stopping_its_own_server_before_the_check_is_sent_back(self):
        def script(s, prompt):
            if len(s.prompts) == 1:
                s.shell.call('run', {'argv': ['sleep', '30'], 'background': True, 'name': 'web'})
                s.shell.call('stop_service', {'name': 'web'})
                return _result([{'kind': 'file_exists', 'path': 'never.txt'}])
            return 'ok'

        conv = self._conv(script)
        self._start(conv)
        self._wait('done')
        self.assertIn('stopped `web`', self.sessions[0].prompts[1])


class DownNowTest(_Harness, unittest.TestCase):
    def test_a_later_message_that_took_it_down_downgrades_the_verdict(self):
        def script(s, prompt):
            ready = os.path.join(s.shell.root, 'ready.txt')
            if len(s.prompts) == 1:
                s.shell.call('write_file', {'path': 'ready.txt', 'content': 'up'})
                return _result([READY])
            os.remove(ready)  # what `docker compose down` does to the app, here
            return 'Stopped it as you asked.'

        self._keep_open()
        conv = self._conv(script)
        self._start(conv)
        self.assertTrue(self._wait('done')['outcome']['verified'])
        conv.say('stop everything')
        out = self._wait('done', 2)['outcome']
        self.assertFalse(out['verified'])
        self.assertTrue(out['down_now'])


if __name__ == '__main__':
    unittest.main()
