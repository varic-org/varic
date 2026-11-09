"""Trial mode (`install.sh --trial`): the hosted backend over plain HTTP on the server's IP.

The hosted settings force nothing HTTPS-only (no SSL redirect, no Secure cookies, no HSTS; HSTS
lives in nginx's HTTPS vhost alone), and every origin they trust comes from .env.prod. So the
.env.prod a trial writes is the whole switch: these tests boot the hosted settings on exactly
that file, and sign in over plain HTTP with the values it yields.

    infra/scripts/backend_tests.sh devtools.tests.test_trial_http
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from django.contrib.auth.models import User
from django.test import Client, SimpleTestCase, TestCase, override_settings

BACKEND = Path(__file__).resolve().parents[2]
ROOT = BACKEND.parents[1]
IP = '203.0.113.7'  # TEST-NET-3: documentation only
KEYS = (
    'SECURE_SSL_REDIRECT',
    'SESSION_COOKIE_SECURE',
    'CSRF_COOKIE_SECURE',
    'SECURE_HSTS_SECONDS',
    'ALLOWED_HOSTS',
    'CSRF_TRUSTED_ORIGINS',
    'CORS_ALLOWED_ORIGINS',
    'PUBLIC_APP_URL',
)


def boot(host, *trial):
    """config.settings as the backend container loads it from what env.sh wrote."""
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, '.env.prod')
        subprocess.run(
            [
                'bash',
                str(ROOT / 'infra/scripts/selfhost/env.sh'),
                str(ROOT / '.env.prod.example'),
                out,
                host,
                *trial,
            ],
            check=True,
            capture_output=True,
        )
        with open(out, encoding='utf-8') as fh:
            env = dict(
                line.split('=', 1)
                for line in fh.read().splitlines()
                if line and line[0] != '#' and '=' in line
            )
    code = (
        'import json, config.settings as s; print(json.dumps({k: getattr(s, k, None) for k in %r}))'
        % (KEYS,)
    )
    p = subprocess.run(
        [sys.executable, '-c', code],
        cwd=BACKEND,
        env={**os.environ, **env},
        capture_output=True,
        text=True,
    )
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


class TrialSettingsTest(SimpleTestCase):
    def test_a_trial_env_trusts_only_its_own_http_origin(self):
        s = boot(IP, '1')
        self.assertEqual(s['ALLOWED_HOSTS'], [IP])
        self.assertEqual(s['CSRF_TRUSTED_ORIGINS'], [f'http://{IP}'])
        self.assertEqual(s['CORS_ALLOWED_ORIGINS'], [f'http://{IP}'])
        self.assertEqual(s['PUBLIC_APP_URL'], f'http://{IP}')

    def test_nothing_forces_https_on_either_install(self):
        for s in (boot(IP, '1'), boot('varic.example.com')):
            self.assertFalse(s['SECURE_SSL_REDIRECT'])
            self.assertFalse(s['SESSION_COOKIE_SECURE'])
            self.assertFalse(s['CSRF_COOKIE_SECURE'])
            self.assertFalse(s['SECURE_HSTS_SECONDS'])

    def test_a_domain_env_still_trusts_only_https(self):
        s = boot('varic.example.com')
        self.assertEqual(s['CSRF_TRUSTED_ORIGINS'], ['https://varic.example.com'])
        self.assertEqual(s['PUBLIC_APP_URL'], 'https://varic.example.com')


@override_settings(ALLOWED_HOSTS=[IP], CSRF_TRUSTED_ORIGINS=[f'http://{IP}'])
class TrialSignInTest(TestCase):
    def setUp(self):
        User.objects.create_user(
            'admin@203-0-113-7.invalid', 'admin@203-0-113-7.invalid', 'a-long-pass'
        )
        self.client = Client(enforce_csrf_checks=True, HTTP_HOST=IP)

    def _login(self, origin):
        self.client.get('/api/devtools/csrf/')
        return self.client.post(
            '/api/devtools/login/',
            data={'email': 'admin@203-0-113-7.invalid', 'password': 'a-long-pass'},
            content_type='application/json',
            HTTP_X_CSRFTOKEN=self.client.cookies['csrftoken'].value,
            HTTP_ORIGIN=origin,
        )

    def test_the_trial_admin_signs_in_over_plain_http(self):
        r = self._login(f'http://{IP}')
        self.assertEqual(r.status_code, 200, r.content)
        session = r.cookies['sessionid']
        self.assertEqual(session['secure'], '', 'a Secure cookie never comes back over HTTP')
        self.assertEqual(self.client.get('/api/devtools/me/').status_code, 200)

    def test_another_origin_is_still_refused(self):
        self.assertEqual(self._login('http://198.51.100.9').status_code, 403)
