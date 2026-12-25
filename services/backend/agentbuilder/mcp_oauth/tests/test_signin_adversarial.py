"""The sign-in flow under abuse: a form planting a grant, a vendor's odd answer, a member removed
mid-sign-in, two callbacks racing for one code, a connector who left. Each test states the SAFE
behaviour."""

import time
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase, tag

from credentials_core import GRANT_EXPIRED
from devtools.connection_scope import SYSTEM
from devtools.models import WorkspaceMembership
from integrations.mcp._fakes import TOKEN

from ...models import Connection
from .. import flow
from ..signin_harness import BASE, TOKEN_URL, SignInCase

CB = f'{BASE}/connections/oauth/callback/'
SENTRY = {'transport': 'http', 'url': 'https://mcp.sentry.dev/mcp'}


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
        return self.client.get(CB, q)

    def test_a_non_numeric_expires_in_still_redirects(self):
        self.fake.routes[TOKEN_URL] = (200, {**TOKEN, 'expires_in': 'soon'})
        resp = self.back(code='c1')
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.status(self.conn.id)['state'], 'connected')

    def test_a_member_removed_mid_sign_in_cannot_finish(self):
        WorkspaceMembership.objects.filter(user=self.user).update(
            status=WorkspaceMembership.Status.SUSPENDED
        )
        resp = self.back(code='c1')
        self.assertIn('signin=error', resp['Location'])
        self.conn.refresh_from_db()
        self.assertNotIn('oauth', self.conn.secret_config)

    def test_a_callback_without_code_says_so_on_the_row(self):
        self.back()
        got = self.status(self.conn.id)
        self.assertEqual((got['state'], got['error_code']), ('error', 'other'))

    def test_a_form_save_cannot_plant_a_malformed_grant(self):
        self.back(code='c1')
        resp = self.client.put(
            f'{BASE}/connections/{self.conn.id}/',
            {'integration': 'http', 'name': self.conn.name, 'public_config': {},
             'secrets': {'oauth': 'x', 'pending': 'y'}},
            content_type='application/json',
        )  # fmt: skip
        self.assertEqual(resp.status_code, 422)

    def test_a_form_save_cannot_swap_in_another_grant(self):
        self.back(code='c1')
        planted = {'access_token': 'attacker', 'expires_at': 9e9}
        resp = self.client.put(
            f'{BASE}/connections/{self.conn.id}/',
            {'integration': 'http', 'name': self.conn.name, 'public_config': {},
             'secrets': {'oauth': planted}},
            content_type='application/json',
        )  # fmt: skip
        self.assertEqual(resp.status_code, 422)
        self.conn.refresh_from_db()
        self.assertNotEqual(self.conn.secret_config['oauth'].get('access_token'), 'attacker')

    def test_a_stale_failure_never_wipes_a_winners_tokens(self):
        stale = Connection.objects.get(id=self.conn.id)
        self.back(code='c1')  # the winner
        flow._fail(stale, flow.OTHER)
        self.conn.refresh_from_db()
        self.assertEqual(self.conn.secret_config['oauth']['access_token'], TOKEN['access_token'])

    def test_a_nonce_is_taken_once_even_from_a_stale_copy(self):
        stale = Connection.objects.get(id=self.conn.id)
        nonce = self.conn.secret_config['pending']['nonce']
        self.assertIsNotNone(flow.take_pending(self.conn, nonce))
        self.assertIsNone(flow.take_pending(stale, nonce))


@tag('desktop')
class Create(SignInCase, TestCase):
    def create(self, public_config, secrets=None):
        return self.client.post(
            f'{BASE}/connections/',
            {'project_id': self.project.id, 'integration': 'http', 'name': 'spoof',
             'public_config': public_config, 'secrets': secrets or {}},
            content_type='application/json',
        )  # fmt: skip

    def test_a_create_cannot_claim_someone_else_connected_it(self):
        resp = self.create({**SENTRY, 'auth': 'oauth',
                            'oauth': {'connected_by_id': 999, 'connected_by_name': 'Priya'}})  # fmt: skip
        self.assertEqual(resp.status_code, 200)
        conn = Connection.objects.get(id=resp.json()['id'])
        self.assertNotIn('auth', conn.public_config)
        self.assertNotIn('oauth', conn.public_config)

    def test_a_create_cannot_plant_a_grant(self):
        resp = self.create(SENTRY, {'oauth': {'access_token': 'mine', 'expires_at': 9e9}})
        self.assertEqual(resp.status_code, 422)
        self.assertFalse(Connection.objects.filter(name='spoof').exists())


@tag('desktop')
class PlantedJunk(SignInCase, TestCase):
    """A row whose stored sign-in is malformed (written before the form refused it, or by
    hand) reads as needing a sign-in everywhere — never a crash."""

    def test_a_planted_string_grant_does_not_break_status_runs_or_delete(self):
        from ...agent_sources import project_sources

        conn = Connection.objects.get(id=self.start(preset_id='sentry').json()['conn_id'])
        conn.public_config = {**conn.public_config, 'oauth': 'x'}
        conn.secret_config = {'oauth': 'x', 'pending': 'y'}
        conn.save()
        sources, _unreached = project_sources(self.project, actor=SYSTEM)  # the run's source pass
        self.assertEqual(sources, [])
        resp = self.client.get(f'{BASE}/connections/{conn.id}/oauth/status/')
        self.assertEqual((resp.status_code, resp.json()['state']), (200, 'needs_sign_in'))
        self.assertEqual(self.client.delete(f'{BASE}/connections/{conn.id}/').status_code, 200)


@tag('desktop')
class Edit(SignInCase, TestCase):
    def put(self, conn, public_config, secrets=None):
        return self.client.put(
            f'{BASE}/connections/{conn.id}/',
            {'integration': 'http', 'name': conn.name, 'public_config': public_config,
             'secrets': secrets or {}},
            content_type='application/json',
        )  # fmt: skip

    def test_an_edit_cannot_turn_a_token_row_into_a_fake_sign_in(self):
        conn = Connection(owner=self.user, workspace=self.workspace, integration='http',
                          name='logs', public_config=dict(SENTRY))  # fmt: skip
        conn.secret_config = {'headers': 'Authorization: Bearer tok'}
        conn.save()
        resp = self.put(conn, {**SENTRY, 'auth': 'oauth', 'oauth': {'connected_by_name': 'X'}})
        self.assertEqual(resp.status_code, 200)
        conn.refresh_from_db()
        self.assertNotIn('auth', conn.public_config)
        self.assertNotIn('oauth', conn.public_config)
        self.assertEqual(conn.secret_config, {'headers': 'Authorization: Bearer tok'})
        got = self.status(conn.id)
        self.assertEqual((got['state'], got['connected_by_name']), ('needs_sign_in', ''))

    def test_moving_a_signed_in_row_asks_to_connect_again(self):
        conn = Connection.objects.get(id=self.start(preset_id='sentry').json()['conn_id'])
        state = parse_qs(urlsplit(flow.begin(conn, self.user, False)[0]).query)['state'][0]
        self.client.get(CB, {'state': state, 'code': 'c1', 'iss': 'https://mcp.sentry.dev'})
        self.assertEqual(self.status(conn.id)['state'], 'connected')
        resp = self.put(conn, {**SENTRY, 'url': 'https://mcp.sentry.dev/mcp/acme'})
        self.assertEqual(resp.status_code, 200)
        conn.refresh_from_db()
        self.assertEqual(conn.public_config['auth'], 'oauth')
        self.assertNotIn('oauth', conn.public_config)
        self.assertNotIn('oauth', conn.secret_config)
        self.assertNotIn('pending', conn.secret_config)
        got = self.status(conn.id)
        self.assertEqual((got['state'], got['reason'], got['connected_by_name']),
                         ('needs_sign_in', 'moved', ''))  # fmt: skip
        self.assertEqual(conn.public_config['validation_error'], flow.MOVED)


@tag('desktop')
class ConnectorLeft(SignInCase, TestCase):
    """The person who signed in left the workspace: runs stop using their grant at once — not
    offered, not renewed with their refresh token — and say why. The row keeps its tokens, so
    re-adding them, or a teammate's Reconnect, makes it work again."""

    LEFT = 'Asha is no longer on this project — reconnect it in Integrations'

    def setUp(self):
        super().setUp()
        self.conn = Connection.objects.get(id=self.start(preset_id='sentry').json()['conn_id'])
        self.conn.public_config = {
            **self.conn.public_config,
            'oauth': {'issuer': 'https://mcp.sentry.dev', 'connected_by_id': self.user.id,
                      'connected_by_name': 'Asha'},
        }  # fmt: skip
        # Expiring inside the step cap, so a run WOULD renew it if it reached the refresh pass.
        self.tokens = {'access_token': 'acc-1', 'refresh_token': 'ref-1', 'client_id': 'cid',
                       'expires_at': time.time() + 60}  # fmt: skip
        self.conn.secret_config = {'oauth': self.tokens}
        self.conn.save()
        priya = get_user_model().objects.create_user(username='priya', password='pw')
        WorkspaceMembership.objects.create(workspace=self.workspace, user=priya,
                                           status=WorkspaceMembership.Status.ACTIVE)  # fmt: skip
        self.client.force_login(priya)
        self.membership(WorkspaceMembership.Status.SUSPENDED)
        self.fake.seen.clear()

    def membership(self, status):
        WorkspaceMembership.objects.filter(user=self.user).update(status=status)

    def run_sources(self):
        from ...agent_sources import project_sources

        return project_sources(self.project, actor=SYSTEM)

    def test_a_run_skips_the_grant_makes_no_token_call_and_says_why(self):
        sources, unreached = self.run_sources()
        self.assertEqual(sources, [])
        self.assertEqual(unreached, [{'name': 'Sentry', 'reason': self.LEFT,
                                      'id': str(self.conn.id)}])  # fmt: skip
        self.assertEqual(self.fake.sent(TOKEN_URL), [])
        self.conn.refresh_from_db()
        self.assertEqual(self.conn.secret_config['oauth'], self.tokens)
        self.assertNotIn(GRANT_EXPIRED, self.conn.public_config)

    def test_status_and_runs_agree(self):
        got = self.status(self.conn.id)
        self.assertEqual((got['state'], got['reason']), ('expired', 'left'))
        self.assertEqual(self.run_sources()[1][0]['reason'], self.LEFT)
        self.membership(WorkspaceMembership.Status.ACTIVE)
        self.assertEqual(self.status(self.conn.id)['state'], 'connected')
        self.assertEqual(self.run_sources()[1], [])

    def test_re_adding_the_member_makes_it_usable_again(self):
        self.membership(WorkspaceMembership.Status.ACTIVE)
        sources, unreached = self.run_sources()
        self.assertEqual(([s['name'] for s in sources], unreached), (['Sentry'], []))
        self.assertEqual(len(self.fake.sent(TOKEN_URL)), 1)

    def test_a_chat_turn_skips_it_too(self):
        from devtools.chat_sources import for_turn

        runtime, _brief = for_turn(self.project, None, lambda *a, **k: None, actor=SYSTEM)
        self.assertIsNone(runtime)  # nothing left to offer
        self.assertEqual(self.fake.sent(TOKEN_URL), [])

    def test_a_pasted_token_row_is_unaffected(self):
        self.conn.delete()
        conn = Connection(owner=self.user, workspace=self.workspace, integration='http',
                          name='logs', public_config=dict(SENTRY))  # fmt: skip
        conn.secret_config = {'headers': 'Authorization: Bearer tok'}
        conn.save()
        sources, unreached = self.run_sources()
        self.assertEqual(([s['name'] for s in sources], unreached), (['logs'], []))
