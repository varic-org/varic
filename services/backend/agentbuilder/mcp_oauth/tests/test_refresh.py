"""A signed-in connection is renewed before a run offers it — on the server, never mid-run.

Run:
    bash infra/scripts/backend_tests.sh agentbuilder.mcp_oauth.tests.test_refresh
    SQLITE_LANE_ALL=1 bash infra/scripts/backend_tests_sqlite.sh agentbuilder.mcp_oauth.tests.test_refresh
"""

import threading
import time
from unittest import mock

import httpx
from django.contrib.auth import get_user_model
from django.test import TestCase, TransactionTestCase, tag

from credentials_core import GRANT_EXPIRED
from credentials_core.sources import RENEW_FAILED, resolve_sources
from devtools.connection_scope import SYSTEM
from devtools.factories import public_dns
from integrations.mcp._fakes import AS_META, AS_URL, MCP, TOKEN, FakeAS, sentry_as

from ...agent_sources import project_sources
from ...fixtures import project_for
from ...models import Connection, McpOAuthClient
from .. import refresh
from ..refresh import MARGIN, fresh

NOW = 1_800_000_000
TOKEN_URL = AS_META['token_endpoint']
ROTATED = {**TOKEN, 'access_token': 'acc-2', 'refresh_token': 'ref-2', 'expires_in': 2592000}


def _expiring(seconds):
    return {'access_token': 'acc-1', 'refresh_token': 'ref-1', 'expires_at': NOW + seconds,
            'scope': 'org:read', 'client_id': 'cid'}  # fmt: skip


class _Rows:
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')

    def _conn(self, tokens, **kw):
        c = Connection(project=self.project, owner=self.user, integration='http', name='Sentry',
                       **kw)  # fmt: skip
        c.public_config = {
            'transport': 'http',
            'url': MCP,
            'auth': 'oauth',
            'oauth': {'issuer': 'https://mcp.sentry.dev', 'resource': MCP,
                      'connected_by_id': self.user.id, 'connected_by_name': 'Asha'},
        }  # fmt: skip
        c.secret_config = {'oauth': tokens} if tokens else {}
        c.save()
        return c

    def _rows(self, *conns):
        from ...agent_sources import _rows

        return [
            r
            for r in _rows(self.project, actor=SYSTEM)
            if not conns or r['id'] in {c.id for c in conns}
        ]


@tag('desktop')
class TheMargin(_Rows, TestCase):
    def test_a_token_good_past_the_step_cap_is_not_touched(self):
        fake = sentry_as()
        self._conn(_expiring(MARGIN + 60))
        rows = self._rows()
        self.assertEqual(fresh(rows, http=fake.client(), now=NOW), rows)
        self.assertEqual(fake.seen, [])

    def test_a_token_expiring_inside_the_step_cap_is_renewed(self):
        fake = sentry_as(**{TOKEN_URL: (200, ROTATED)})
        c = self._conn(_expiring(MARGIN - 60))
        [row] = fresh(self._rows(), http=fake.client(), now=NOW)
        self.assertEqual(row['secret_config']['oauth']['access_token'], 'acc-2')
        self.assertEqual(len(fake.sent(TOKEN_URL)), 1)
        c.refresh_from_db()
        self.assertEqual(c.secret_config['oauth']['access_token'], 'acc-2')

    def test_the_margin_is_the_step_wall_clock_plus_five_minutes(self):
        from llm_core.sources.budget import DEFAULT_MINUTE_CAP

        self.assertEqual(MARGIN, DEFAULT_MINUTE_CAP * 60 + 300)

    def test_a_headers_row_a_turned_off_row_and_a_deselected_row_are_never_renewed(self):
        fake = sentry_as()
        self._conn(_expiring(-1), enabled=False)
        kept = self._conn(_expiring(-1))
        plain = Connection.objects.create(project=self.project, owner=self.user,
                                          integration='http', name='logs',
                                          public_config={'url': 'https://logs.example/mcp'})  # fmt: skip
        rows = self._rows()
        self.assertEqual(fresh(rows, selected={str(plain.id)}, http=fake.client(), now=NOW), rows)
        self.assertEqual(fake.seen, [])
        self.assertTrue(kept.id)


@tag('desktop')
class Rotation(_Rows, TestCase):
    def test_the_rotated_refresh_token_replaces_the_old_one(self):
        fake = sentry_as(**{TOKEN_URL: (200, ROTATED)})
        c = self._conn(_expiring(10))
        fresh(self._rows(), http=fake.client(), now=NOW)
        c.refresh_from_db()
        got = c.secret_config['oauth']
        self.assertEqual(got['refresh_token'], 'ref-2')
        self.assertEqual(got['expires_at'], NOW + 2592000)
        self.assertEqual(got['client_id'], 'cid')
        self.assertNotIn('ref-1', repr(c.secret_config))

    def test_the_refresh_names_the_resource_and_the_client(self):
        fake = sentry_as(**{TOKEN_URL: (200, ROTATED)})
        self._conn(_expiring(10))
        fresh(self._rows(), http=fake.client(), now=NOW)
        body = fake.sent(TOKEN_URL)[0].content.decode()
        self.assertIn('client_id=cid', body)
        self.assertIn('resource=https%3A%2F%2Fmcp.sentry.dev%2Fmcp', body)
        self.assertEqual([str(r.url) for r in fake.seen], [AS_URL, TOKEN_URL])


@tag('desktop')
class AGrantThatIsGone(_Rows, TestCase):
    def test_invalid_grant_marks_it_expired_clears_the_tokens_and_names_who_signed_in(self):
        fake = sentry_as(**{TOKEN_URL: (400, {'error': 'invalid_grant'})})
        c = self._conn(_expiring(10))
        rows = fresh(self._rows(), http=fake.client(), now=NOW)
        c.refresh_from_db()
        self.assertIs(c.public_config[GRANT_EXPIRED], True)
        self.assertNotIn('oauth', c.secret_config)
        sources, unreached = resolve_sources(rows, 'cloud')
        self.assertEqual(sources, [])
        self.assertEqual(
            unreached,
            [
                {
                    'name': 'Sentry',
                    'reason': 'Asha’s sign-in expired — reconnect it in Integrations',
                    'id': str(c.id),
                }
            ],
        )

    def test_a_401_from_the_token_endpoint_reads_the_same(self):
        fake = sentry_as(**{TOKEN_URL: (401, {})})
        c = self._conn(_expiring(10))
        fresh(self._rows(), http=fake.client(), now=NOW)
        c.refresh_from_db()
        self.assertIs(c.public_config[GRANT_EXPIRED], True)

    def test_invalid_client_also_forgets_the_registration(self):
        McpOAuthClient.objects.create(issuer='https://mcp.sentry.dev', redirect_uri='https://v/cb',
                                      client_id='cid')  # fmt: skip
        fake = sentry_as(**{TOKEN_URL: (401, {'error': 'invalid_client'})})
        self._conn(_expiring(10))
        fresh(self._rows(), http=fake.client(), now=NOW)
        self.assertFalse(McpOAuthClient.objects.exists())

    def test_no_refresh_token_and_past_expiry_is_expired_without_a_call(self):
        fake = sentry_as()
        c = self._conn({**_expiring(-5), 'refresh_token': None})
        fresh(self._rows(), http=fake.client(), now=NOW)
        c.refresh_from_db()
        self.assertIs(c.public_config[GRANT_EXPIRED], True)
        self.assertEqual(fake.sent(TOKEN_URL), [])


@tag('desktop')
class AServerThatCannotBeReached(_Rows, TestCase):
    def _down(self, request):
        raise httpx.ConnectError('refused', request=request)

    def test_the_row_is_dropped_for_this_run_with_a_reason_and_not_marked(self):
        for fake in (FakeAS({AS_URL: self._down}), sentry_as(**{TOKEN_URL: self._down}),
                     sentry_as(**{TOKEN_URL: (503, {})})):  # fmt: skip
            Connection.objects.all().delete()
            c = self._conn(_expiring(10))
            before = c.secret_config
            [row] = fresh(self._rows(), http=fake.client(), now=NOW)
            self.assertIs(row[RENEW_FAILED], True)
            c.refresh_from_db()
            self.assertNotIn(GRANT_EXPIRED, c.public_config)
            self.assertEqual(c.secret_config, before)
            sources, unreached = resolve_sources([row], 'cloud')
            self.assertEqual(sources, [])
            self.assertEqual(
                unreached,
                [
                    {
                        'name': 'Sentry',
                        'reason': 'couldn’t reach Sentry to renew the sign-in',
                        'id': str(c.id),
                    }
                ],
            )


_dns = public_dns()


@tag('desktop')
class BothPlanesRenewBeforeTheyResolve(_Rows, TestCase):
    def setUp(self):
        super().setUp()
        _dns.start()
        self.addCleanup(_dns.stop)

    def test_a_workflow_step_dials_with_the_renewed_token(self):
        fake = sentry_as(**{TOKEN_URL: (200, ROTATED)})
        self._conn(_expiring(10))
        with mock.patch.object(refresh, 'time', mock.Mock(time=lambda: NOW)), \
                mock.patch('agentbuilder.mcp_oauth.net.guarded', lambda: fake.client()):  # fmt: skip
            sources, unreached = project_sources(self.project, actor=SYSTEM)
        self.assertEqual(unreached, [])
        self.assertEqual(sources[0]['auth']['headers'], {'Authorization': 'Bearer acc-2'})

    def test_a_chat_turn_dials_with_the_renewed_token(self):
        from devtools import chat_sources

        fake = sentry_as(**{TOKEN_URL: (200, ROTATED)})
        self._conn(_expiring(10))
        built = {}

        def build(sources, *a, **kw):
            built['sources'] = sources
            return mock.Mock(
                names=lambda: [], offered=lambda: [], unreached=lambda: [], refused=lambda: []
            )

        with mock.patch.object(refresh, 'time', mock.Mock(time=lambda: NOW)), \
                mock.patch('agentbuilder.mcp_oauth.net.guarded', lambda: fake.client()), \
                mock.patch.object(chat_sources.sources_mod, 'build', build):  # fmt: skip
            chat_sources.for_turn(self.project, None, lambda _e: None, actor=SYSTEM)
        self.assertEqual(built['sources'][0]['auth']['headers'], {'Authorization': 'Bearer acc-2'})


@tag('desktop')
class OneWinner(_Rows, TransactionTestCase):
    """Two runs starting together on one expiring row make ONE token call: the second waits
    on the row lock, re-reads, and finds it already renewed. A rotating server would kill
    the first renewal's token with the second call, so this is correctness, not thrift.

    SQLite serialises writers (IMMEDIATE); Postgres takes the row lock — the Postgres lane
    proves the `select_for_update` half."""

    def test_two_concurrent_renewals_make_one_token_call(self):
        calls = []
        gate = threading.Event()

        def token(request):
            calls.append(request)
            gate.wait(2)
            return httpx.Response(200, json=ROTATED)

        fake = sentry_as(**{TOKEN_URL: token})
        self._conn(_expiring(10))
        rows = self._rows()
        out, errors = [], []

        def run():
            from django.db import connection

            try:
                out.append(fresh(rows, http=fake.client(), now=NOW))
            except Exception as exc:  # noqa: BLE001 — surfaced by the assertion below
                errors.append(exc)
            finally:
                connection.close()

        threads = [threading.Thread(target=run) for _ in range(2)]
        for t in threads:
            t.start()
        time.sleep(0.3)
        gate.set()
        for t in threads:
            t.join(10)
        self.assertEqual(errors, [])
        self.assertEqual(len(calls), 1)
        self.assertEqual([o[0]['secret_config']['oauth']['access_token'] for o in out],
                         ['acc-2', 'acc-2'])  # fmt: skip
