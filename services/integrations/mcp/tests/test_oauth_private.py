"""A source's sign-in endpoints may be plain http once the operator's allowlist is set (R797).
`check_url` makes no lookup: the server's pinning client judges the addresses it dials
(`agentbuilder/mcp_oauth/tests/test_store.PlainHttpIsJudgedOnThePinnedAddress`).

Run from services/:
    python -m unittest integrations.mcp.tests.test_oauth_private -v
"""

import unittest
from unittest import mock

from credentials_core import private_reach
from integrations.mcp import oauth

URL = 'http://sso.corp.example/token'


class PlainHttpWithAList(unittest.TestCase):
    def test_with_a_list_http_passes_to_the_pinning_client_without_a_lookup(self):
        policy = private_reach.load('10.20.0.0/16', discovered=())
        with (
            mock.patch.object(private_reach, '_installed', policy),
            mock.patch('socket.getaddrinfo') as lookup,
        ):
            self.assertEqual(oauth.check_url(URL), URL)
        lookup.assert_not_called()

    def test_with_no_list_http_is_loopback_only(self):
        with mock.patch.object(private_reach, '_installed', private_reach.EMPTY):
            self.assertEqual(oauth.check_url('http://127.0.0.1:9/t'), 'http://127.0.0.1:9/t')
            with self.assertRaises(oauth.OAuthDiscoveryError):
                oauth.check_url(URL)


class TheBrowserSignInPageStaysHttps(unittest.TestCase):
    """The person's browser opens `authorization_endpoint`; no server pin judges it, so a list
    never buys it plain http."""

    def test_a_list_does_not_let_the_browser_page_be_plain_http(self):
        policy = private_reach.load('10.20.0.0/16', discovered=())
        with mock.patch.object(private_reach, '_installed', policy):
            with self.assertRaises(oauth.OAuthDiscoveryError):
                oauth._browser_url('http://sso.corp.example/authorize')
            self.assertEqual(
                oauth._browser_url('https://sso.corp.example/authorize'),
                'https://sso.corp.example/authorize',
            )
            self.assertEqual(oauth._browser_url('http://localhost:9/a'), 'http://localhost:9/a')


class ABadListFailsClosedAtRunTime(unittest.TestCase):
    def test_a_process_that_never_validated_gets_no_private_reach(self):
        with (
            mock.patch.object(private_reach, '_installed', None),
            mock.patch.dict('os.environ', {private_reach.ENV: 'qa-db.corp.internal'}),
            self.assertLogs(private_reach.log, 'ERROR'),
        ):
            self.assertIs(private_reach.current(), private_reach.EMPTY)


if __name__ == '__main__':
    unittest.main()
