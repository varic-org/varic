"""`login_ok` signs in and proves a page past the login (R439 §7), against a real HTTP server
shaped like Django's login: a CSRF cookie and hidden token, a session cookie, a redirect.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_predicates_login -v
"""

from __future__ import annotations

import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from setup_core import predicates
from setup_core.model import Predicate
from setup_core.predicates_login import CLIENT_RENDERED, login_wall

ENV = {'SETUP_TEST_USER': 'varic-test@example.com', 'SETUP_TEST_PASSWORD': 'pw-123'}

LOGIN_PAGE = """<!doctype html><html><head><title>Log in | Django site admin</title></head>
<body><form action="/admin/login/?next=/admin/" method="post" id="login-form">
<input type="hidden" name="csrfmiddlewaretoken" value="TOKEN">
<label for="id_username">Username:</label>
<input type="text" name="username" autofocus required id="id_username">
<label for="id_password">Password:</label>
<input type="password" name="password" required id="id_password">
<input type="submit" value="Log in"></form></body></html>"""


class _Django(BaseHTTPRequestHandler):
    spa = False
    #: `CSRF_COOKIE_DOMAIN`, as a project's own settings may name it.
    cookie_domain = ''

    def log_message(self, *a):
        pass

    def _send(self, code, body='', headers=()):
        self.send_response(code)
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        cookies = self.headers.get('Cookie') or ''
        if self.path.startswith('/admin/login/'):
            if self.spa:
                return self._send(200, '<html><body><div id="root"></div></body></html>')
            domain = f'; Domain={self.cookie_domain}' if self.cookie_domain else ''
            return self._send(200, LOGIN_PAGE, [('Set-Cookie', f'csrftoken=TOKEN{domain}; Path=/')])
        if self.path == '/public/':
            return self._send(200, '<div id="__next">Welcome</div>')
        if self.path == '/start/' and 'sessionid=ok' in cookies:
            # A signed-in newcomer is sent to a page only the frontend serves.
            return self._send(302, '', [('Location', '/welcome/')])
        if self.path == '/admin/':
            if 'sessionid=ok' in cookies:
                return self._send(200, '<h1>Site administration</h1>')
            return self._send(302, '', [('Location', '/admin/login/?next=/admin/')])
        self._send(404)

    def do_POST(self):
        form = urllib.parse.parse_qs(self.rfile.read(int(self.headers['Content-Length'])).decode())
        cookies = self.headers.get('Cookie') or ''
        good = (
            form.get('csrfmiddlewaretoken') == ['TOKEN']
            and 'csrftoken=TOKEN' in cookies
            and form.get('username') == [ENV['SETUP_TEST_USER']]
            and form.get('password') == [ENV['SETUP_TEST_PASSWORD']]
        )
        if not good:
            said = '<ul class="errorlist nonfield"><li>Please enter a correct username and password.</li></ul>'
            return self._send(200, LOGIN_PAGE.replace('<label', said + '<label', 1))
        self._send(302, '', [('Location', '/admin/'), ('Set-Cookie', 'sessionid=ok; Path=/')])


class _Served:
    def _serve(self, spa=False, host='127.0.0.1', cookie_domain=''):
        handler = type('H', (_Django,), {'spa': spa, 'cookie_domain': cookie_domain})
        server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return f'http://{host}:{server.server_address[1]}'

    def _check(self, base, env=ENV, then_url_path='/admin/', **kw):
        pred = Predicate.from_dict(
            {
                'kind': 'login_ok',
                'login_url': f'{base}/admin/login/?next=/admin/',
                'then_url': f'{base}{then_url_path}',
                'contains': 'Site administration',
                **kw,
            }
        )
        return predicates.evaluate_all([pred], wait_s=0, env=env)


class LoginOkTest(_Served, unittest.TestCase):
    def test_it_signs_in_with_the_csrf_token_and_reaches_the_page_past_the_login(self):
        passed, details = self._check(self._serve())
        self.assertTrue(passed, details)
        self.assertNotIn('partial', details[0])
        self.assertNotIn('pw-123', details[0]['detail'])

    def test_a_csrf_cookie_the_app_set_for_localhost_goes_back_with_the_sign_in(self):
        # Django with CSRF_COOKIE_DOMAIN = 'localhost': the cookie names a dotless domain.
        passed, details = self._check(self._serve(host='localhost', cookie_domain='localhost'))
        self.assertTrue(passed, details)
        self.assertNotIn('partial', details[0])

    def test_a_page_missing_behind_a_good_sign_in_is_not_called_a_failed_sign_in(self):
        passed, details = self._check(self._serve(), then_url_path='/nothing')
        self.assertFalse(passed)
        self.assertIn('answered 404', details[0]['detail'])
        self.assertNotIn('did not take', details[0]['detail'])

    def test_it_says_where_a_signed_in_person_was_sent_when_that_page_is_missing(self):
        base = self._serve()
        passed, details = self._check(base, then_url_path='/start/')
        self.assertFalse(passed)
        self.assertIn(f'sent it on to {base}/welcome/, which answered 404', details[0]['detail'])
        self.assertIn('the sign-in worked', details[0]['detail'])

    def test_a_page_anyone_can_open_does_not_prove_the_sign_in(self):
        passed, details = self._check(self._serve(), then_url_path='/public/', contains='__next')
        self.assertFalse(passed)
        self.assertIn('to someone who is not signed in', details[0]['detail'])

    def test_a_wrong_password_lands_back_on_the_form_and_fails(self):
        passed, details = self._check(self._serve(), env={**ENV, 'SETUP_TEST_PASSWORD': 'no'})
        self.assertFalse(passed)
        detail = details[0]['detail']
        # The app refused it, said in the app's own words -- never "the sign-in worked".
        self.assertIn('refused the test login', detail)
        self.assertIn('Please enter a correct username and password.', detail)
        self.assertNotIn('sign-in worked', detail)

    def test_no_saved_login_fails_naming_the_tool(self):
        passed, details = self._check(self._serve(), env={})
        self.assertFalse(passed)
        self.assertIn('make_test_login', details[0]['detail'])

    def test_a_client_rendered_login_passes_as_partial(self):
        passed, details = self._check(self._serve(spa=True))
        self.assertTrue(passed)
        self.assertEqual(details[0]['partial'], CLIENT_RENDERED)


class LoginWallTest(_Served, unittest.TestCase):
    def test_a_redirect_to_login_and_a_password_form_are_walls(self):
        base = self._serve()
        self.assertIn('redirects to a login page', login_wall(f'{base}/admin/'))
        self.assertIn('serves a login form', login_wall(f'{base}/admin/login/'))
        self.assertEqual(login_wall(f'{base}/nothing'), '')


class FormErrorTest(unittest.TestCase):
    def test_the_apps_own_message_is_read_off_the_form(self):
        from setup_core.predicates_login import form_error

        page = (
            '<div class="error-container d-none"></div>'
            '<p class="form-error">The team you&#x27;re trying to access is inactive.</p>'
        )
        self.assertEqual(form_error(page), "The team you're trying to access is inactive.")
        self.assertEqual(form_error('<form><input type="password"></form>'), '')


if __name__ == '__main__':
    unittest.main()
