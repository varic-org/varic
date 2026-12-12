"""The MCP authorization protocol, against a fake Sentry-shaped authorization server.

Run from services/:
    python -m unittest integrations.mcp.tests.test_oauth -v

Every response shape below is what mcp.sentry.dev answered on 2026-12-11: the 401's
`WWW-Authenticate`, the protected-resource and authorization-server metadata, the DCR answer
and the token answers (lower-case `bearer`, a `resource` echo, a rotated refresh token).
"""

import ast
import json
import time
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx

from integrations.mcp import oauth

from .._fakes import AS_META, AS_URL, CHALLENGE, MCP, PRM, PRM_URL, TOKEN, FakeAS, sentry_as


class Discovery(unittest.TestCase):
    def test_the_challenge_header_leads_to_the_authorization_server(self):
        fake = sentry_as()
        got = oauth.discover(fake.client(), MCP, CHALLENGE)
        self.assertEqual(got['issuer'], 'https://mcp.sentry.dev')
        self.assertEqual(got['token_endpoint'], 'https://mcp.sentry.dev/oauth/token')
        self.assertEqual(got['resource'], MCP)
        self.assertEqual([str(r.url) for r in fake.seen], [PRM_URL, AS_URL])

    def test_without_the_header_the_well_known_path_is_tried(self):
        fake = sentry_as()
        got = oauth.discover(fake.client(), MCP, None)
        self.assertEqual(got['issuer'], 'https://mcp.sentry.dev')
        self.assertEqual(str(fake.seen[0].url), PRM_URL)

    def test_an_issuer_with_a_path_falls_back_to_openid_configuration(self):
        prm = {**PRM, 'authorization_servers': ['https://auth.example/tenant']}
        meta = {**AS_META, 'issuer': 'https://auth.example/tenant'}
        oidc = 'https://auth.example/.well-known/openid-configuration/tenant'
        fake = FakeAS({PRM_URL: (200, prm), oidc: (200, meta)})
        got = oauth.discover(fake.client(), MCP, CHALLENGE)
        self.assertEqual(got['issuer'], 'https://auth.example/tenant')
        self.assertIn(
            'https://auth.example/.well-known/oauth-authorization-server/tenant',
            [str(r.url) for r in fake.seen],
        )

    def test_a_server_without_S256_is_refused(self):
        fake = FakeAS(
            {
                PRM_URL: (200, PRM),
                AS_URL: (200, {**AS_META, 'code_challenge_methods_supported': ['plain']}),
            }
        )
        with self.assertRaisesRegex(oauth.OAuthDiscoveryError, 'S256'):
            oauth.discover(fake.client(), MCP, CHALLENGE)

    def test_a_server_naming_no_challenge_methods_is_refused(self):
        meta = {k: v for k, v in AS_META.items() if k != 'code_challenge_methods_supported'}
        fake = FakeAS({PRM_URL: (200, PRM), AS_URL: (200, meta)})
        with self.assertRaises(oauth.OAuthDiscoveryError):
            oauth.discover(fake.client(), MCP, CHALLENGE)

    def test_a_plain_http_endpoint_on_a_public_host_is_refused(self):
        meta = {**AS_META, 'token_endpoint': 'http://mcp.sentry.dev/oauth/token'}
        fake = FakeAS({PRM_URL: (200, PRM), AS_URL: (200, meta)})
        with self.assertRaisesRegex(oauth.OAuthDiscoveryError, 'https'):
            oauth.discover(fake.client(), MCP, CHALLENGE)

    def test_a_plain_http_metadata_address_in_the_header_is_never_fetched(self):
        fake = sentry_as()
        header = 'Bearer resource_metadata="http://mcp.sentry.dev/.well-known/x"'
        with self.assertRaises(oauth.OAuthDiscoveryError):
            oauth.discover(fake.client(), MCP, header)
        self.assertEqual(fake.seen, [])

    def test_loopback_may_be_plain_http(self):
        local = 'http://127.0.0.1:9000/mcp'
        prm = {'resource': local, 'authorization_servers': ['http://127.0.0.1:9000']}
        meta = {
            **AS_META,
            'issuer': 'http://127.0.0.1:9000',
            'authorization_endpoint': 'http://127.0.0.1:9000/authorize',
            'token_endpoint': 'http://127.0.0.1:9000/token',
            'registration_endpoint': 'http://localhost:9000/register',
            'revocation_endpoint': None,
        }
        fake = FakeAS(
            {
                'http://127.0.0.1:9000/.well-known/oauth-protected-resource/mcp': (200, prm),
                'http://127.0.0.1:9000/.well-known/oauth-authorization-server': (200, meta),
            }
        )
        self.assertEqual(oauth.discover(fake.client(), local, None)['issuer'], meta['issuer'])

    def test_metadata_for_another_resource_is_refused(self):
        fake = FakeAS(
            {
                PRM_URL: (200, {**PRM, 'resource': 'https://evil.example/mcp'}),
                AS_URL: (200, AS_META),
            }
        )
        with self.assertRaises(oauth.OAuthDiscoveryError):
            oauth.discover(fake.client(), MCP, CHALLENGE)

    def test_an_issuer_that_does_not_match_its_address_is_refused(self):
        fake = FakeAS(
            {PRM_URL: (200, PRM), AS_URL: (200, {**AS_META, 'issuer': 'https://evil.example'})}
        )
        with self.assertRaises(oauth.OAuthDiscoveryError):
            oauth.discover(fake.client(), MCP, CHALLENGE)

    def test_a_refresh_reads_the_recorded_issuer_alone(self):
        fake = sentry_as()
        meta = oauth.server_metadata(fake.client(), 'https://mcp.sentry.dev')
        self.assertEqual(meta['token_endpoint'], AS_META['token_endpoint'])
        self.assertEqual([str(r.url) for r in fake.seen], [AS_URL])

    def test_an_unreachable_server_is_a_network_error(self):
        def down(request):
            raise httpx.ConnectError('refused', request=request)

        fake = FakeAS({PRM_URL: down})
        with self.assertRaises(oauth.OAuthNetworkError):
            oauth.discover(fake.client(), MCP, CHALLENGE)


class Registration(unittest.TestCase):
    def test_registers_a_public_client_for_the_redirect(self):
        fake = FakeAS(
            {AS_META['registration_endpoint']: (201, {'client_id': 'cid', 'redirect_uris': ['x']})}
        )
        got = oauth.register(fake.client(), AS_META, 'http://127.0.0.1:8123/cb', 'Varic')
        self.assertEqual(got, {'client_id': 'cid', 'client_secret': None})
        body = json.loads(fake.seen[0].content)
        self.assertEqual(body['redirect_uris'], ['http://127.0.0.1:8123/cb'])
        self.assertEqual(body['token_endpoint_auth_method'], 'none')
        self.assertEqual(body['grant_types'], ['authorization_code', 'refresh_token'])
        self.assertEqual(body['client_name'], 'Varic')

    def test_a_refusal_is_a_discovery_error(self):
        fake = FakeAS({AS_META['registration_endpoint']: (400, {'error': 'invalid_redirect_uri'})})
        with self.assertRaisesRegex(oauth.OAuthDiscoveryError, 'invalid_redirect_uri'):
            oauth.register(fake.client(), AS_META, 'https://x.example/cb', 'Varic')

    def test_no_registration_endpoint_is_a_discovery_error(self):
        meta = {**AS_META, 'registration_endpoint': None}
        with self.assertRaises(oauth.OAuthDiscoveryError):
            oauth.register(FakeAS({}).client(), meta, 'https://x.example/cb', 'Varic')


class AuthorizeUrl(unittest.TestCase):
    def test_carries_pkce_state_and_resource_and_no_scope_by_default(self):
        verifier, challenge = oauth.pkce()
        self.assertGreaterEqual(len(verifier), 43)
        url = oauth.authorize_url(AS_META, 'cid', 'https://v.example/cb', 'st', challenge, MCP)
        parts = urlsplit(url)
        self.assertEqual(
            f'{parts.scheme}://{parts.netloc}{parts.path}', AS_META['authorization_endpoint']
        )
        q = {k: v[0] for k, v in parse_qs(parts.query).items()}
        self.assertEqual(
            q,
            {
                'response_type': 'code',
                'client_id': 'cid',
                'redirect_uri': 'https://v.example/cb',
                'state': 'st',
                'code_challenge': challenge,
                'code_challenge_method': 'S256',
                'resource': MCP,
            },
        )

    def test_a_scope_is_sent_when_given(self):
        url = oauth.authorize_url(AS_META, 'c', 'https://v/cb', 's', 'x' * 43, MCP, scope='a b')
        self.assertEqual(parse_qs(urlsplit(url).query)['scope'], ['a b'])

    def test_each_pair_is_fresh_and_s256(self):
        import base64
        import hashlib

        (v1, c1), (v2, _c2) = oauth.pkce(), oauth.pkce()
        self.assertNotEqual(v1, v2)
        want = base64.urlsafe_b64encode(hashlib.sha256(v1.encode()).digest()).rstrip(b'=').decode()
        self.assertEqual(c1, want)


class Issuer(unittest.TestCase):
    def test_a_matching_iss_passes(self):
        oauth.check_iss(AS_META, 'https://mcp.sentry.dev')

    def test_a_mismatched_iss_is_refused(self):
        with self.assertRaises(oauth.IssuerMismatch):
            oauth.check_iss(AS_META, 'https://evil.example')

    def test_a_missing_iss_is_refused_when_the_server_promised_one(self):
        with self.assertRaises(oauth.IssuerMismatch):
            oauth.check_iss(AS_META, None)

    def test_a_missing_iss_passes_when_the_server_never_promised_one(self):
        meta = {**AS_META, 'authorization_response_iss_parameter_supported': False}
        oauth.check_iss(meta, None)


class Tokens(unittest.TestCase):
    def _form(self, request):
        return {k: v[0] for k, v in parse_qs(request.content.decode()).items()}

    def test_exchange_sends_code_verifier_and_resource(self):
        fake = FakeAS({AS_META['token_endpoint']: (200, TOKEN)})
        now = 1_000_000
        got = oauth.exchange(
            fake.client(), AS_META, code='c0de', verifier='v' * 43, client_id='cid',
            redirect_uri='https://v.example/cb', resource=MCP, now=now,
        )  # fmt: skip
        self.assertEqual(
            got,
            {
                'access_token': 'acc-1',
                'refresh_token': 'ref-1',
                'expires_at': now + 3600,
                'scope': 'org:read project:read',
            },
        )
        form = self._form(fake.seen[0])
        self.assertEqual(form['grant_type'], 'authorization_code')
        self.assertEqual(form['code'], 'c0de')
        self.assertEqual(form['code_verifier'], 'v' * 43)
        self.assertEqual(form['client_id'], 'cid')
        self.assertEqual(form['redirect_uri'], 'https://v.example/cb')
        self.assertEqual(form['resource'], MCP)
        self.assertNotIn('client_secret', form)

    def test_refresh_returns_the_rotated_refresh_token(self):
        rotated = {
            **TOKEN,
            'access_token': 'acc-2',
            'refresh_token': 'ref-2',
            'expires_in': 2592000,
        }
        fake = FakeAS({AS_META['token_endpoint']: (200, rotated)})
        got = oauth.refresh(
            fake.client(), AS_META, refresh_token='ref-1', client_id='cid', resource=MCP
        )
        self.assertEqual(got['refresh_token'], 'ref-2')
        self.assertAlmostEqual(got['expires_at'], time.time() + 2592000, delta=5)
        form = self._form(fake.seen[0])
        self.assertEqual(form['grant_type'], 'refresh_token')
        self.assertEqual(form['refresh_token'], 'ref-1')
        self.assertEqual(form['resource'], MCP)

    def test_refresh_without_rotation_keeps_the_token_it_sent(self):
        same = {k: v for k, v in TOKEN.items() if k != 'refresh_token'}
        fake = FakeAS({AS_META['token_endpoint']: (200, same)})
        got = oauth.refresh(
            fake.client(), AS_META, refresh_token='ref-1', client_id='cid', resource=MCP
        )
        self.assertEqual(got['refresh_token'], 'ref-1')

    def test_a_non_numeric_expires_in_reads_as_none_sent(self):
        fake = FakeAS({AS_META['token_endpoint']: (200, {**TOKEN, 'expires_in': 'soon'})})
        got = oauth.exchange(
            fake.client(), AS_META, code='c', verifier='v' * 43, client_id='cid',
            redirect_uri='https://v.example/cb', resource=MCP,
        )  # fmt: skip
        self.assertIsNone(got['expires_at'])
        got = oauth.refresh(
            fake.client(), AS_META, refresh_token='r', client_id='cid', resource=MCP
        )
        self.assertIsNone(got['expires_at'])

    def test_a_client_secret_travels_in_the_form(self):
        fake = FakeAS({AS_META['token_endpoint']: (200, TOKEN)})
        oauth.refresh(
            fake.client(),
            AS_META,
            refresh_token='r',
            client_id='cid',
            resource=MCP,
            client_secret='s',
        )
        self.assertEqual(self._form(fake.seen[0])['client_secret'], 's')

    def test_invalid_grant_is_typed(self):
        for status in (400, 401):
            fake = FakeAS({AS_META['token_endpoint']: (status, {'error': 'invalid_grant'})})
            with self.assertRaises(oauth.InvalidGrant):
                oauth.refresh(
                    fake.client(), AS_META, refresh_token='r', client_id='c', resource=MCP
                )

    def test_invalid_client_is_typed(self):
        for error in ('invalid_client', 'unauthorized_client'):
            fake = FakeAS({AS_META['token_endpoint']: (401, {'error': error})})
            with self.assertRaises(oauth.InvalidClient):
                oauth.refresh(
                    fake.client(), AS_META, refresh_token='r', client_id='c', resource=MCP
                )

    def test_a_server_error_or_a_dead_socket_is_a_network_error(self):
        def down(request):
            raise httpx.ReadTimeout('slow', request=request)

        for handler in ((503, {}), down):
            fake = FakeAS({AS_META['token_endpoint']: handler})
            with self.assertRaises(oauth.OAuthNetworkError):
                oauth.refresh(
                    fake.client(), AS_META, refresh_token='r', client_id='c', resource=MCP
                )

    def test_the_token_call_has_a_ten_second_ceiling(self):
        fake = FakeAS({AS_META['token_endpoint']: (200, TOKEN)})
        oauth.refresh(fake.client(), AS_META, refresh_token='r', client_id='c', resource=MCP)
        self.assertEqual(fake.seen[0].extensions['timeout']['read'], 10.0)

    def test_revoke_is_best_effort(self):
        fake = FakeAS({AS_META['revocation_endpoint']: (200, {})})
        self.assertTrue(oauth.revoke(fake.client(), AS_META, 'ref-1', 'cid'))
        self.assertEqual(self._form(fake.seen[0])['token'], 'ref-1')
        down = FakeAS({AS_META['revocation_endpoint']: (500, {})})
        self.assertFalse(oauth.revoke(down.client(), AS_META, 'ref-1', 'cid'))
        self.assertFalse(
            oauth.revoke(down.client(), {**AS_META, 'revocation_endpoint': None}, 't', 'c')
        )


class TheCallerNamesTheClient(unittest.TestCase):
    def test_the_clients_user_agent_is_never_replaced(self):
        """The host's client says who it is (the backend's `net.guarded`); this module adds no
        name of its own, so it imports no host to find one."""
        fake = sentry_as(**{AS_META['registration_endpoint']: (201, {'client_id': 'cid'})})
        http = httpx.Client(transport=httpx.MockTransport(fake), headers={'User-Agent': 'host/1'})
        oauth.register(http, oauth.discover(http, MCP, CHALLENGE), 'https://v/cb', 'Varic')
        self.assertEqual({r.headers['user-agent'] for r in fake.seen}, {'host/1'})


class Purity(unittest.TestCase):
    def test_the_protocol_module_names_no_host_framework(self):
        tree = ast.parse(Path(oauth.__file__).read_text())
        roots = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots |= {a.name.split('.')[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                roots.add(node.module.split('.')[0])
        self.assertIn('httpx', roots)  # the haystack is not empty
        self.assertFalse(roots & {'django', 'devtools', 'agentbuilder', 'ninja', 'llm_core'}, roots)


if __name__ == '__main__':
    unittest.main()
