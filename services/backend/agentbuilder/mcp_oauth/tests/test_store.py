"""The install-wide registration cache, and the SSRF-guarded client every sign-in call uses.

Run:
    bash infra/scripts/backend_tests.sh agentbuilder.mcp_oauth.tests.test_store
    SQLITE_LANE_ALL=1 bash infra/scripts/backend_tests_sqlite.sh agentbuilder.mcp_oauth.tests.test_store
"""

import httpx
from django.test import TestCase, tag

from integrations.mcp import oauth
from integrations.mcp._fakes import AS_META, CHALLENGE, MCP, TOKEN, FakeAS, sentry_as

from ...models import McpOAuthClient
from .. import net, store

CB = 'https://varic.example/api/oauth/mcp/callback/'
REG = AS_META['registration_endpoint']


def _registrar():
    issued = iter(f'cid-{n}' for n in range(1, 10))
    return FakeAS({REG: lambda r: httpx.Response(201, json={'client_id': next(issued)})})


@tag('desktop')
class TheRegistrationCache(TestCase):
    def test_a_miss_registers_and_a_hit_does_not(self):
        fake = _registrar()
        first = store.client_for(fake.client(), AS_META, CB)
        again = store.client_for(fake.client(), AS_META, CB)
        self.assertEqual(first, {'client_id': 'cid-1', 'client_secret': None})
        self.assertEqual(again, first)
        self.assertEqual(len(fake.sent(REG)), 1)
        self.assertEqual(McpOAuthClient.objects.get().issuer, AS_META['issuer'])

    def test_a_new_redirect_registers_again(self):
        fake = _registrar()
        store.client_for(fake.client(), AS_META, CB)
        other = store.client_for(fake.client(), AS_META, 'http://127.0.0.1:8123/cb/')
        self.assertEqual(other['client_id'], 'cid-2')
        self.assertEqual(McpOAuthClient.objects.count(), 2)

    def test_a_client_secret_is_stored_encrypted(self):
        fake = FakeAS({REG: (201, {'client_id': 'c', 'client_secret': 'shh'})})
        self.assertEqual(store.client_for(fake.client(), AS_META, CB)['client_secret'], 'shh')
        row = McpOAuthClient.objects.get()
        self.assertNotIn(b'shh', bytes(row.client_secret_enc))
        self.assertEqual(row.client_secret, 'shh')

    def test_a_new_desktop_port_replaces_the_old_ports_row(self):
        """Each desktop launch is a new loopback port: only the current one stays cached, and
        another server's row and a non-loopback row are left alone."""
        fake = _registrar()
        for redirect in ('http://127.0.0.1:8001/cb/', CB, 'http://127.0.0.1:8002/cb/'):
            store.client_for(fake.client(), AS_META, redirect)
        McpOAuthClient.objects.create(issuer='https://other.example', client_id='o',
                                      redirect_uri='http://127.0.0.1:8001/cb/')  # fmt: skip
        store.client_for(fake.client(), AS_META, 'http://localhost:8003/cb/')
        self.assertEqual(
            sorted(McpOAuthClient.objects.values_list('issuer', 'redirect_uri')),
            [('https://mcp.sentry.dev', 'http://localhost:8003/cb/'),
             ('https://mcp.sentry.dev', CB),
             ('https://other.example', 'http://127.0.0.1:8001/cb/')],
        )  # fmt: skip

    def test_a_cache_hit_drops_nothing(self):
        fake = _registrar()
        store.client_for(fake.client(), AS_META, 'http://127.0.0.1:8001/cb/')
        store.client_for(fake.client(), AS_META, 'http://127.0.0.1:8002/cb/')
        store.client_for(fake.client(), AS_META, 'http://127.0.0.1:8002/cb/')
        self.assertEqual(McpOAuthClient.objects.count(), 1)


class TheGuardedClient(TestCase):
    def _ok(self, request):
        return httpx.Response(200, json=TOKEN)

    def test_a_private_token_endpoint_is_refused_before_any_request(self):
        seen = []
        http = net.guarded(private_ok=False, transport=httpx.MockTransport(seen.append))
        meta = {**AS_META, 'token_endpoint': 'https://10.0.0.5/oauth/token'}
        with self.assertRaisesRegex(oauth.OAuthDiscoveryError, '^10.0.0.5 is on a private network'):
            oauth.refresh(http, meta, refresh_token='r', client_id='c', resource='https://x/mcp')
        self.assertEqual(seen, [])

    def test_a_public_host_is_pinned_to_the_address_judged(self):
        seen = []

        def handler(request):
            seen.append(request)
            return self._ok(request)

        http = net.guarded(private_ok=False, transport=httpx.MockTransport(handler))
        meta = {**AS_META, 'token_endpoint': 'https://93.184.216.34/oauth/token'}
        oauth.refresh(http, meta, refresh_token='r', client_id='c', resource='https://x/mcp')
        self.assertEqual(seen[0].url.host, '93.184.216.34')
        self.assertEqual(seen[0].headers['user-agent'], net.user_agent())

    def test_on_this_computer_loopback_is_allowed(self):
        seen = []

        def handler(request):
            seen.append(request)
            return self._ok(request)

        http = net.guarded(private_ok=True, transport=httpx.MockTransport(handler))
        meta = {**AS_META, 'token_endpoint': 'http://127.0.0.1:9000/token'}
        got = oauth.refresh(http, meta, refresh_token='r', client_id='c', resource='https://x/mcp')
        self.assertEqual(got['access_token'], 'acc-1')
        self.assertEqual(seen[0].headers['user-agent'], net.user_agent())

    def test_every_sign_in_request_names_varic_and_its_release(self):
        """Cloudflare in front of mcp.sentry.dev 403s `Python-urllib/3.x`; a named UA passes."""
        from core.release import version

        fake = sentry_as(**{AS_META['registration_endpoint']: (201, {'client_id': 'cid'}),
                            AS_META['token_endpoint']: (200, TOKEN)})  # fmt: skip
        http = net.guarded(private_ok=True, transport=httpx.MockTransport(fake))
        meta = oauth.discover(http, MCP, CHALLENGE)
        oauth.register(http, meta, CB, 'Varic')
        oauth.exchange(http, meta, code='c', verifier='v' * 43, client_id='cid',
                       redirect_uri=CB, resource=MCP)  # fmt: skip
        oauth.refresh(http, meta, refresh_token='r', client_id='cid', resource=MCP)
        oauth.revoke(http, meta, 'r', 'cid')
        self.assertEqual(len(fake.seen), 6)
        self.assertEqual({r.headers['user-agent'] for r in fake.seen},
                         {f'varic/{version()} (+https://varic.ai)'})  # fmt: skip


class PlainHttpIsJudgedOnThePinnedAddress(TestCase):
    """R797: plain http to a sign-in host is decided on the addresses the request is pinned to
    (one lookup), and never to a public one -- even a listed one."""

    def _refresh(self, url, *addresses, allow='10.20.0.0/16, 100.64.0.0/10'):
        from unittest import mock

        from credentials_core import private_reach

        seen = []

        def handler(request):
            seen.append(request)
            return httpx.Response(200, json=TOKEN)

        infos = [(2, 1, 6, '', (a, 0)) for a in addresses]
        policy = private_reach.load(allow, discovered=())
        http = net.guarded(private_ok=False, transport=httpx.MockTransport(handler))
        with (
            mock.patch.object(private_reach, '_installed', policy),
            mock.patch('socket.getaddrinfo', return_value=infos) as lookups,
        ):
            meta = {**AS_META, 'token_endpoint': url}
            oauth.refresh(http, meta, refresh_token='r', client_id='c', resource='https://x/mcp')
        self.assertEqual(lookups.call_count, 1)
        return seen

    def test_an_allowed_private_address_is_dialled_over_http(self):
        seen = self._refresh('http://sso.corp.example/token', '10.20.3.4')
        self.assertEqual(seen[0].url.host, '10.20.3.4')

    def test_a_public_or_translated_address_never_gets_http(self):
        for found in (('93.184.216.34',), ('10.20.3.4', '93.184.216.34'),
                      ('64:ff9b::a14:304',)):  # fmt: skip
            with self.subTest(found=found), self.assertRaises(oauth.OAuthDiscoveryError):
                self._refresh('http://sso.corp.example/token', *found)

    def test_a_listed_public_range_still_needs_https(self):
        with self.assertRaises(oauth.OAuthDiscoveryError):
            self._refresh('http://sso.example/token', '93.184.216.34', allow='93.184.216.0/24')
