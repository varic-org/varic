"""Connect with sign-in, the callback: every guard, and what a finished sign-in writes.

Run:
    SQLITE_LANE_ALL=1 bash infra/scripts/backend_tests_sqlite.sh agentbuilder.mcp_oauth.tests.test_signin_callback
"""

import os
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.core import signing
from django.test import Client, TestCase, override_settings, tag

from credentials_core import GRANT_EXPIRED, VALID, record_state
from integrations.mcp._fakes import TOKEN

from ...models import Connection, McpOAuthClient
from .. import flow, urls
from ..signin_harness import APP, BASE, TOKEN_URL, SignInCase

CB = f'{BASE}/connections/oauth/callback/'


@tag('desktop')
class Callback(SignInCase, TestCase):
    def setUp(self):
        super().setUp()
        got = self.start(preset_id='sentry').json()
        self.conn = Connection.objects.get(id=got['conn_id'])
        self.state = parse_qs(urlsplit(got['authorize_url']).query)['state'][0]

    def back(self, **q):
        q.setdefault('state', self.state)
        q.setdefault('iss', 'https://mcp.sentry.dev')
        resp = self.client.get(CB, q)
        self.assertEqual(resp.status_code, 302)
        return resp['Location']

    def landed(self, location):
        parts = urlsplit(location)
        return parts.path, {k: v[0] for k, v in parse_qs(parts.query).items()}

    def test_success_writes_the_grant_and_who_connected_it(self):
        self.conn.public_config = {**self.conn.public_config, GRANT_EXPIRED: True}
        self.conn.save()
        path, q = self.landed(self.back(code='c1'))
        self.assertEqual(path, '/devtools')
        self.assertEqual(
            q, {'tab': 'integrations', 'signin': 'connected', 'conn': str(self.conn.id)}
        )
        self.conn.refresh_from_db()
        tokens = self.conn.secret_config['oauth']
        self.assertEqual((tokens['access_token'], tokens['refresh_token'], tokens['client_id']),
                         (TOKEN['access_token'], TOKEN['refresh_token'], 'cid'))  # fmt: skip
        signed = self.conn.public_config['oauth']
        self.assertEqual((signed['connected_by_id'], signed['connected_by_name']),
                         (self.user.id, 'Asha'))  # fmt: skip
        self.assertTrue(signed['connected_at'])
        self.assertFalse(self.conn.public_config.get(GRANT_EXPIRED))
        self.assertNotIn('pending', self.conn.secret_config)
        self.assertEqual(record_state(self.conn.public_config, can_check=False), VALID)
        [sent] = self.fake.sent(TOKEN_URL)
        self.assertIn(b'code_verifier=', sent.content)

    def test_the_code_is_spent_once(self):
        self.back(code='c1')
        _path, q = self.landed(self.back(code='c1'))
        self.assertEqual((q['signin'], q['code']), ('error', 'other'))
        self.assertEqual(len(self.fake.sent(TOKEN_URL)), 1)

    def test_a_bad_or_expired_state_is_refused(self):
        _p, q = self.landed(self.back(code='c1', state='forged'))
        self.assertEqual(q['signin'], 'error')
        old = signing.dumps({'conn_id': self.conn.id, 'user_id': self.user.id,
                             'nonce': 'x', 'desktop': False}, salt=flow.SALT)  # fmt: skip
        with mock.patch('agentbuilder.api_workflow_mcp_oauth_callback._loads',
                        side_effect=signing.SignatureExpired('old')):  # fmt: skip
            _p, q = self.landed(self.back(code='c1', state=old))
        self.assertEqual(q['signin'], 'error')
        self.assertEqual(self.fake.sent(TOKEN_URL), [])

    def test_a_nonce_that_is_not_the_rows_is_refused(self):
        forged = signing.dumps({'conn_id': self.conn.id, 'user_id': self.user.id,
                                'nonce': 'not-it', 'desktop': False}, salt=flow.SALT)  # fmt: skip
        _p, q = self.landed(self.back(code='c1', state=forged))
        self.assertEqual(q['code'], 'other')
        self.assertEqual(self.fake.sent(TOKEN_URL), [])

    def test_the_wrong_issuer_is_refused(self):
        _p, q = self.landed(self.back(code='c1', iss='https://evil.test'))
        self.assertEqual(q['code'], 'other')
        self.assertEqual(self.fake.sent(TOKEN_URL), [])
        self.conn.refresh_from_db()
        self.assertNotIn('oauth', self.conn.secret_config)

    def test_someone_else_finishing_is_refused(self):
        mallory = get_user_model().objects.create_user(username='m', password='pw')
        self.client.force_login(mallory)
        _p, q = self.landed(self.back(code='c1'))
        self.assertEqual(q['code'], 'other')
        self.client.logout()
        _p, q = self.landed(self.back(code='c1'))
        self.assertEqual(q['code'], 'other')
        self.assertEqual(self.fake.sent(TOKEN_URL), [])

    def test_access_denied_is_said_on_the_row(self):
        _p, q = self.landed(self.back(error='access_denied'))
        self.assertEqual(q['code'], 'access_denied')
        self.assertEqual(self.status(self.conn.id)['error_code'], 'access_denied')

    def test_a_forgotten_client_is_dropped_and_the_person_sent_back(self):
        self.fake.routes[TOKEN_URL] = (401, {'error': 'invalid_client'})
        _p, q = self.landed(self.back(code='c1'))
        self.assertEqual(q['code'], 'other')
        self.assertFalse(McpOAuthClient.objects.filter(client_id='cid').exists())


@tag('desktop')
class FromTheDesktopApp(SignInCase, TestCase):
    def _start(self):
        got = self.start(preset_id='sentry', desktop=True).json()
        return got['conn_id'], parse_qs(urlsplit(got['authorize_url']).query)['state'][0]

    def test_a_signed_out_system_browser_is_sent_to_sign_in_and_back(self):
        _conn, state = self._start()
        anon = Client()
        resp = anon.get(CB, {'code': 'c1', 'state': state})
        self.assertTrue(resp['Location'].startswith(f'{APP}/sign-in/finish?'))
        self.assertEqual(self.fake.sent(TOKEN_URL), [])
        resp = anon.get(CB, {'code': 'c1', 'state': state, 'resumed': '1'})
        self.assertIn('/sign-in/return?', resp['Location'])

    def test_success_brings_the_app_forward(self):
        _conn, state = self._start()
        resp = self.client.get(CB, {'code': 'c1', 'state': state, 'iss': 'https://mcp.sentry.dev'})
        self.assertEqual(resp['Location'], f'{APP}/open')

    def test_on_the_apps_own_backend_the_loopback_is_the_address_and_no_session_is_needed(self):
        with override_settings(BOX_RPC_TRANSPORT='inproc'), \
                mock.patch.dict(os.environ, {'VARIC_PORT': '8123'}):  # fmt: skip
            self.assertEqual(urls.redirect_uri(),
                             'http://127.0.0.1:8123/api/agent/workflow/connections/oauth/callback/')  # fmt: skip
            conn_id, state = self._start()
            pending = Connection.objects.get(id=conn_id).secret_config['pending']
            self.assertEqual(pending['redirect_uri'], urls.redirect_uri())
            resp = Client().get(CB, {'code': 'c1', 'state': state,
                                     'iss': 'https://mcp.sentry.dev'})  # fmt: skip
        self.assertEqual(resp['Location'],
                         'http://127.0.0.1:8123/sign-in/return?signin=connected')  # fmt: skip
        self.assertEqual(Connection.objects.get(id=conn_id).secret_config['oauth']['access_token'],
                         TOKEN['access_token'])  # fmt: skip

    def test_off_the_desktop_the_address_is_public_app_url(self):
        self.assertEqual(urls.redirect_base(), APP)
