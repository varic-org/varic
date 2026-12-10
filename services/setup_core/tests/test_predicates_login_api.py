"""`login_ok` on an app whose sign-in is an API: a JS frontend on one port, a backend on another.

Real HTTP servers: a "frontend" that serves an empty shell, and a backend with a JSON login that
answers either a token (Django REST framework) or a session cookie behind a CSRF cookie, a page
only a signed-in person gets, and a sign-up endpoint.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_predicates_login_api -v
"""

from __future__ import annotations

import json
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from setup_core import predicates
from setup_core.model import Predicate
from setup_core.plan_schema import _check_predicate

ENV = {'SETUP_TEST_USER': 'varic-test@example.com', 'SETUP_TEST_PASSWORD': 'pw-123456'}
TOKEN = 'tok-0123456789'


class _Backend(BaseHTTPRequestHandler):
    mode = 'token'  # or 'session'
    users: dict = {}

    def log_message(self, *a):
        pass

    def _send(self, code, body='', headers=()):
        self.send_response(code)
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body.encode() if isinstance(body, str) else json.dumps(body).encode())

    def _body(self) -> dict:
        raw = self.rfile.read(int(self.headers.get('Content-Length') or 0)).decode()
        if 'json' in (self.headers.get('Content-Type') or ''):
            return json.loads(raw or '{}')
        return {k: v[0] for k, v in urllib.parse.parse_qs(raw).items()}

    def do_GET(self):
        if self.path == '/api/login/':
            return self._send(405, {'detail': 'GET not allowed'}, [
                ('Set-Cookie', 'csrftoken=CSRF1; Path=/')])  # fmt: skip
        if self.path == '/api/me/':
            authed = self.headers.get('Authorization') == f'Token {TOKEN}' or (
                'sessionid=ok' in (self.headers.get('Cookie') or '')
            )
            if authed:
                return self._send(200, {'email': ENV['SETUP_TEST_USER'], 'team': 'Varic'})
            return self._send(401, {'detail': 'Authentication credentials were not provided.'})
        return self._send(404, 'nope')

    def do_POST(self):
        body = self._body()
        if self.path == '/api/signup/':
            self.users[body.get('email')] = body.get('password1') or body.get('password')
            return self._send(201, {'ok': True})
        if self.path != '/api/login/':
            return self._send(404, 'nope')
        if self.mode == 'session' and self.headers.get('X-CSRFToken') != 'CSRF1':
            return self._send(403, {'detail': 'CSRF Failed'})
        if self.users.get(body.get('email')) != body.get('password'):
            return self._send(400, {'non_field_errors': ['Unable to log in.']})
        if self.mode == 'session':
            return self._send(200, {'ok': True}, [('Set-Cookie', 'sessionid=ok; Path=/')])
        return self._send(200, {'key': TOKEN})


class _Frontend(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'<html><body><div id="__next"></div></body></html>')


def _serve(handler):
    server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f'http://127.0.0.1:{server.server_address[1]}'


class ApiSignInTest(unittest.TestCase):
    def setUp(self):
        _Backend.mode = 'token'
        _Backend.users = {ENV['SETUP_TEST_USER']: ENV['SETUP_TEST_PASSWORD']}
        self.api, self.api_url = _serve(_Backend)
        self.web, self.web_url = _serve(_Frontend)
        for server in (self.api, self.web):
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)

    def _check(self, **kw):
        pred = Predicate.from_dict({
            'kind': 'login_ok', 'app_url': self.web_url + '/',
            'api_login_url': self.api_url + '/api/login/', 'then_url': self.api_url + '/api/me/',
            'contains': 'Varic', **kw,
        })  # fmt: skip
        passed, details = predicates.evaluate_all([pred], wait_s=0, env=ENV)
        return passed, details[0]['detail']

    def test_a_token_api_behind_a_js_frontend_signs_in(self):
        passed, detail = self._check()
        self.assertTrue(passed, detail)
        self.assertIn('signed in as the test login', detail)

    def test_a_session_api_behind_a_csrf_cookie_signs_in(self):
        _Backend.mode = 'session'
        passed, detail = self._check()
        self.assertTrue(passed, detail)

    def test_a_wrong_password_fails_naming_the_endpoint(self):
        _Backend.users = {ENV['SETUP_TEST_USER']: 'something-else'}
        passed, detail = self._check()
        self.assertFalse(passed)
        self.assertIn('/api/login/ refused the test login (400)', detail)

    def test_the_app_signs_the_test_login_up_when_there_is_no_account_command(self):
        _Backend.users = {}
        passed, detail = self._check(signup_url=self.api_url + '/api/signup/')
        self.assertTrue(passed, detail)

    def test_a_frontend_that_is_down_fails(self):
        passed, detail = self._check(app_url=self.api_url + '/missing/')
        self.assertFalse(passed)
        self.assertIn('answered 404', detail)

    def test_the_password_never_appears_in_the_detail(self):
        _Backend.users = {}
        for kw in ({}, {'signup_url': self.api_url + '/api/signup/'}):
            _passed, detail = self._check(**kw)
            self.assertNotIn(ENV['SETUP_TEST_PASSWORD'], detail)


class SchemaTest(unittest.TestCase):
    def test_an_api_login_needs_no_login_page(self):
        problems: list = []
        raw = {'kind': 'login_ok', 'api_login_url': 'http://x/api/login/',
               'then_url': 'http://x/api/me/', 'contains': 'me'}  # fmt: skip
        pred = _check_predicate(raw, 'end_predicate', problems)
        self.assertEqual(problems, [])
        self.assertEqual(Predicate.from_dict(pred.to_dict()).api_login_url, 'http://x/api/login/')

    def test_one_of_the_two_sign_ins_is_required(self):
        problems: list = []
        _check_predicate({'kind': 'login_ok', 'then_url': 'u', 'contains': 'c'}, 'e', problems)
        self.assertTrue(any('api_login_url' in p for p in problems), problems)


if __name__ == '__main__':
    unittest.main()
