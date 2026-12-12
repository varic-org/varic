"""Connect with sign-in, the session-authed half: start, the by-address probe, status,
disconnect, cancel, and Remove signing out first.

Run:
    SQLITE_LANE_ALL=1 bash infra/scripts/backend_tests_sqlite.sh agentbuilder.mcp_oauth.tests.test_signin_api
"""

import time
from urllib.parse import parse_qs, urlsplit

import httpx
from django.contrib.auth import get_user_model
from django.test import TestCase, tag

from credentials_core import GRANT_EXPIRED
from devtools.models import WorkspaceMembership
from integrations.mcp._fakes import CHALLENGE, MCP

from ...models import Connection
from ..signin_harness import BASE, CALLBACK, REGISTER, SignInCase, fake_server


def _signed_in(conn, user, **public):
    conn.public_config = {
        **conn.public_config,
        'oauth': {'issuer': 'https://mcp.sentry.dev', 'connected_by_id': user.id,
                  'connected_by_name': 'Asha', 'connected_at': '2026-12-03T10:00:00+00:00'},
        **public,
    }  # fmt: skip
    conn.secret_config = {'oauth': {'access_token': 'acc-1', 'refresh_token': 'ref-1',
                                    'client_id': 'cid'}}  # fmt: skip
    conn.save()
    return conn


@tag('desktop')
class Start(SignInCase, TestCase):
    def test_a_preset_start_makes_the_row_and_answers_where_to_sign_in(self):
        got = self.start(preset_id='sentry').json()
        conn = Connection.objects.get(id=got['conn_id'])
        self.assertEqual(conn.integration, 'http')
        self.assertEqual(conn.name, 'Sentry')
        self.assertEqual(conn.workspace_id, self.workspace.id)
        self.assertEqual(conn.public_config,
                         {'transport': 'http', 'url': MCP, 'preset': 'sentry', 'auth': 'oauth'})  # fmt: skip
        pending = conn.secret_config['pending']
        self.assertEqual(pending['redirect_uri'], CALLBACK)
        self.assertEqual(pending['client_id'], 'cid')
        self.assertEqual(set(pending), {'verifier', 'nonce', 'redirect_uri', 'client_id',
                                        'issuer', 'resource', 'created'})  # fmt: skip

        q = parse_qs(urlsplit(got['authorize_url']).query)
        self.assertTrue(got['authorize_url'].startswith('https://mcp.sentry.dev/oauth/authorize?'))
        self.assertEqual(q['code_challenge_method'], ['S256'])
        self.assertEqual(q['resource'], [MCP])
        self.assertEqual(q['redirect_uri'], [CALLBACK])
        self.assertIn('state', q)
        self.assertNotIn('scope', q)
        self.assertEqual(got['error_code'], '')
        self.assertEqual(self.status(conn.id)['state'], 'waiting')

    def test_a_second_sign_in_to_one_vendor_is_a_second_row_named_apart(self):
        self.start(preset_id='sentry')
        got = self.start(preset_id='sentry').json()
        self.assertEqual(Connection.objects.get(id=got['conn_id']).name, 'Sentry 2')

    def test_reconnect_reuses_the_row(self):
        first = self.start(preset_id='sentry').json()['conn_id']
        again = self.start(conn_id=first).json()
        self.assertEqual(again['conn_id'], first)
        self.assertEqual(Connection.objects.count(), 1)

    def test_a_typed_address_needs_a_free_name(self):
        ok = self.start(url='https://logs.acme.com/mcp', name='acme logs')
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(self.start(url='https://logs.acme.com/mcp', name='acme logs').status_code,
                         422)  # fmt: skip

    def test_a_server_refusing_to_register_us_is_refused_address(self):
        self.fake.routes[REGISTER] = (400, {'error': 'invalid_redirect_uri'})
        got = self.start(preset_id='sentry').json()
        self.assertEqual((got['authorize_url'], got['error_code']), ('', 'refused_address'))
        self.assertEqual(self.status(got['conn_id'])['error_code'], 'refused_address')

    def test_someone_elses_row_is_404(self):
        mine = self.start(preset_id='sentry').json()['conn_id']
        other = get_user_model().objects.create_user(username='x', password='pw')
        self.client.force_login(other)
        self.assertEqual(self.start(conn_id=mine).status_code, 404)
        self.assertEqual(self.client.get(f'{BASE}/connections/{mine}/oauth/status/').status_code,
                         404)  # fmt: skip
        self.assertEqual(
            self.client.post(f'{BASE}/connections/{mine}/oauth/disconnect/').status_code, 404
        )


@tag('desktop')
class Status(SignInCase, TestCase):
    def setUp(self):
        super().setUp()
        self.conn = Connection.objects.create(
            workspace=self.workspace, owner=self.user, integration='http', name='Sentry',
            public_config={'transport': 'http', 'url': MCP, 'auth': 'oauth'},
        )  # fmt: skip

    def test_nobody_signed_in(self):
        self.assertEqual(self.status(self.conn.id)['state'], 'needs_sign_in')

    def test_connected_says_who_and_when(self):
        _signed_in(self.conn, self.user)
        got = self.status(self.conn.id)
        self.assertEqual(got['state'], 'connected')
        self.assertEqual(got['connected_by_name'], 'Asha')
        self.assertIs(got['connected_by_you'], True)
        self.assertEqual(got['connected_at'], '2026-12-03T10:00:00+00:00')

    def test_expired_and_left(self):
        _signed_in(self.conn, self.user, **{GRANT_EXPIRED: True})
        self.assertEqual(self.status(self.conn.id)['reason'], 'expired')
        self.conn.public_config = {k: v for k, v in self.conn.public_config.items()
                                   if k != GRANT_EXPIRED}  # fmt: skip
        self.conn.save()
        priya = get_user_model().objects.create_user(username='priya', password='pw')
        WorkspaceMembership.objects.create(workspace=self.workspace, user=priya,
                                           status=WorkspaceMembership.Status.ACTIVE)  # fmt: skip
        self.client.force_login(priya)
        self.assertEqual(self.status(self.conn.id)['connected_by_you'], False)
        WorkspaceMembership.objects.filter(user=self.user).update(
            status=WorkspaceMembership.Status.SUSPENDED
        )
        got = self.status(self.conn.id)
        self.assertEqual((got['state'], got['reason']), ('expired', 'left'))

    def test_a_stale_wait_is_over(self):
        self.conn.secret_config = {'pending': {'nonce': 'n', 'created': time.time() - 16 * 60}}
        self.conn.save()
        self.assertEqual(self.status(self.conn.id)['state'], 'needs_sign_in')

    def test_cancel_stops_the_wait_and_keeps_a_grant(self):
        _signed_in(self.conn, self.user)
        self.start(conn_id=self.conn.id)
        self.assertEqual(self.status(self.conn.id)['state'], 'waiting')
        got = self.client.post(f'{BASE}/connections/{self.conn.id}/oauth/cancel/').json()
        self.assertEqual(got['state'], 'connected')


@tag('desktop')
class SignOut(SignInCase, TestCase):
    def setUp(self):
        super().setUp()
        self.conn = _signed_in(Connection.objects.create(
            workspace=self.workspace, owner=self.user, integration='http', name='Sentry',
            public_config={'transport': 'http', 'url': MCP, 'auth': 'oauth'},
        ), self.user)  # fmt: skip

    def _revoked(self):
        return [r.content for r in self.fake.sent('https://mcp.sentry.dev/oauth/token')]

    def test_disconnect_revokes_and_keeps_the_row(self):
        got = self.client.post(f'{BASE}/connections/{self.conn.id}/oauth/disconnect/').json()
        self.assertEqual(got['state'], 'needs_sign_in')
        self.assertTrue(any(b'token=ref-1' in body for body in self._revoked()))
        self.conn.refresh_from_db()
        self.assertNotIn('oauth', self.conn.secret_config)
        self.assertNotIn('oauth', self.conn.public_config)
        self.assertEqual(self.conn.public_config['auth'], 'oauth')

    def test_remove_signs_out_first(self):
        resp = self.client.delete(f'{BASE}/connections/{self.conn.id}/')
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Connection.objects.filter(id=self.conn.id).exists())
        self.assertTrue(any(b'token=ref-1' in body for body in self._revoked()))

    def test_a_vendor_that_cannot_be_reached_does_not_stop_a_sign_out(self):
        def down(request):
            raise httpx.ConnectError('refused', request=request)

        self.fake = fake_server(**{'https://mcp.sentry.dev/oauth/token': down})
        self.client.post(f'{BASE}/connections/{self.conn.id}/oauth/disconnect/')
        self.conn.refresh_from_db()
        self.assertNotIn('oauth', self.conn.secret_config)


@tag('desktop')
class Probe(SignInCase, TestCase):
    def _probe(self, url):
        return self.client.post(f'{BASE}/connections/oauth/probe/', {'url': url},
                                content_type='application/json').json()  # fmt: skip

    def test_a_401_naming_resource_metadata_needs_a_sign_in(self):
        self.fake.routes[MCP] = lambda r: httpx.Response(
            401, headers={'WWW-Authenticate': CHALLENGE}
        )
        self.assertEqual(self._probe(MCP), {'needs_oauth': True})

    def test_a_plain_401_or_no_answer_does_not(self):
        self.fake.routes[MCP] = (401, {})
        self.assertEqual(self._probe(MCP), {'needs_oauth': False})
        self.assertEqual(self._probe('https://nothing.test/mcp'), {'needs_oauth': False})
        self.assertEqual(self._probe('npx -y some-server'), {'needs_oauth': False})


@tag('desktop')
class Catalog(SignInCase, TestCase):
    def test_the_catalog_says_sentry_signs_in(self):
        got = self.client.get(f'/api/devtools/projects/{self.project.id}/integrations/catalog/')
        sentry = next(p for p in got.json()['presets'] if p['id'] == 'sentry')
        self.assertEqual(sentry['auth_modes'], ['oauth', 'token'])
