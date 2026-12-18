"""The app is checked past its login (R439 §7): Varic makes a local test login the agent never
sees, keeps it as masked project secrets, names it in the runbook, refuses it against a remote
database, and does not call a login screen "running".

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_make_login -v
"""

from __future__ import annotations

import json
import os
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

from setup_core.redact import Redactor
from setup_core.tests.test_predicates_login import _Django
from setup_engine.home_harness import isolate_home
from setup_engine.local import LocalMachine
from setup_engine.make_login import TestLogin
from setup_engine.project_secrets import ProjectSecrets
from setup_engine.tests.test_conversation import _Harness


class _Kept:
    def __init__(self):
        self.stored: dict = {}
        self.events: list = []

    def secrets(self, env=None):
        s = ProjectSecrets(
            Redactor(),
            self.events.append,
            dict(env or {}),
            persist=lambda n, v: self.stored.__setitem__(n, v),
        )
        s.machine = LocalMachine('/tmp')
        return s


class MakeTestLoginTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_it_saves_a_masked_login_the_agent_never_sees_and_aliases_it(self):
        kept = _Kept()
        s = kept.secrets()
        text, is_error = TestLogin(s).tool(
            {'as': {'DJANGO_SUPERUSER_PASSWORD': 'SETUP_TEST_PASSWORD'}}
        )
        self.assertFalse(is_error, text)
        pw = kept.stored['SETUP_TEST_PASSWORD']
        self.assertEqual(kept.stored['SETUP_TEST_USER'], 'varic-test@example.com')
        self.assertGreaterEqual(len(pw), 20)
        self.assertNotIn(pw, text)
        self.assertEqual(s.machine.env['DJANGO_SUPERUSER_PASSWORD'], pw)
        self.assertEqual(s.redactor.text(f'password {pw}'), 'password ' + s.redactor.text(pw))
        self.assertNotIn(pw, s.redactor.text(pw))
        self.assertEqual(
            [e['name'] for e in kept.events], ['SETUP_TEST_USER', 'SETUP_TEST_PASSWORD']
        )

    def test_a_login_from_an_earlier_run_is_the_same_login(self):
        kept = _Kept()
        s = kept.secrets({'SETUP_TEST_USER': 'u@x', 'SETUP_TEST_PASSWORD': 'kept-pw'})
        TestLogin(s).tool({})
        self.assertEqual(kept.stored, {})
        self.assertEqual(s.machine.env['SETUP_TEST_PASSWORD'], 'kept-pw')

    def test_never_against_a_remote_database(self):
        kept = _Kept()
        text, is_error = TestLogin(kept.secrets(), lambda: 'db.prod is not on this machine').tool(
            {}
        )
        self.assertTrue(is_error)
        self.assertIn('will not make a test login', text)
        self.assertEqual(kept.stored, {})

    def test_an_alias_must_carry_the_login_and_be_a_safe_name(self):
        text, is_error = TestLogin(_Kept().secrets()).tool(
            {'as': {'LD_PRELOAD': 'SETUP_TEST_USER'}}
        )
        self.assertTrue(is_error)


def _result(checks):
    return '# Run it\n\nsteps\n\n```setup-result\n' + json.dumps({'end_check': checks}) + '\n```'


class PastTheLoginTest(_Harness, unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        super().setUp()
        server = ThreadingHTTPServer(('127.0.0.1', 0), _Django)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.base = f'http://127.0.0.1:{server.server_address[1]}'
        # A test account is made only against a database varic can prove is local.
        with open(os.path.join(self.repo, '.env'), 'w') as fh:
            fh.write('DATABASE_URL=postgres://app@localhost:5432/app\n')

    def test_reaching_the_login_screen_is_not_running(self):
        page = {'kind': 'http_ok', 'url': f'{self.base}/admin/login/', 'contains': 'Log in'}

        def script(s, prompt):
            return _result([page])

        conv = self._conv(script)
        self._start(conv)
        out = self._wait('done')['outcome']
        self.assertFalse(out['verified'])
        self.assertFalse(out['partial'])
        wall = [d for d in out['end_details'] if not d['passed']]
        self.assertIn('serves a login form', wall[0]['detail'])
        self.assertIn('make_test_login', wall[0]['detail'])

    def test_signing_in_and_reaching_the_page_past_it_verifies_and_the_runbook_names_the_login(
        self,
    ):
        login = {
            'kind': 'login_ok',
            'login_url': f'{self.base}/admin/login/?next=/admin/',
            'then_url': f'{self.base}/admin/',
            'contains': 'Site administration',
        }

        def script(s, prompt):
            s.shell.call('make_test_login', {})
            # The fake Django accepts exactly this login.
            from setup_core.tests import test_predicates_login as fake

            patch = mock.patch.dict(
                fake.ENV,
                SETUP_TEST_USER=conv.env['SETUP_TEST_USER'],
                SETUP_TEST_PASSWORD=conv.env['SETUP_TEST_PASSWORD'],
            )
            patch.start()
            self.addCleanup(patch.stop)
            return _result([login])

        conv = self._conv(script)
        self._start(conv)
        out = self._wait('done')['outcome']
        self.assertTrue(out['verified'], out['end_details'])
        self.assertIn('Test login: `$SETUP_TEST_USER`', out['runbook'])
        self.assertNotIn(conv.env['SETUP_TEST_PASSWORD'], json.dumps(self.events))


if __name__ == '__main__':
    unittest.main()


class LoginWallOnAWorkerTest(unittest.TestCase):
    """Live 2026-12-18: on a worker the login page alone was taken as partial, so a run
    skipped the test login. A worker signs in inside the box: it fails as on a laptop."""

    def test_a_login_page_on_a_worker_fails_and_asks_for_a_test_login(self):
        from setup_engine import agent

        form = '<form method="post"><input name="username"><input type="password" name="p"></form>'

        class _Box:
            def fetch(self, url, timeout_s):
                return 200, form

        page = {'kind': 'http_ok', 'url': 'http://localhost:8000/accounts/login/'}
        got = agent._login_wall([page], _Box())
        self.assertFalse(got['passed'])
        self.assertNotIn('partial', got)
        self.assertIn('make_test_login', got['detail'])
