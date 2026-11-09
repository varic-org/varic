"""A source is dialled only where its address was judged: a server dialling for others refuses
internal addresses and pins the one it judged.

Run from services/:
    python -m unittest credentials_core.tests.test_source_destination -v
"""

import asyncio
import socket
import unittest
from unittest import mock

from credentials_core import urlguard
from credentials_core.sources import guard
from llm_core.sources.mcp_sdk import _default_client


def _source(url):
    return {'id': '1', 'name': 'logs', 'transport': 'http', 'url': url, 'auth': {}}


def _resolves_to(ip):
    return mock.patch('socket.getaddrinfo', return_value=[(socket.AF_INET, 0, 0, '', (ip, 0))])


class TheGuard(unittest.TestCase):
    def test_a_server_refuses_internal_and_plain_http_addresses(self):
        for url, ip in (
            ('https://169.254.169.254/mcp', '169.254.169.254'),
            ('https://localhost/mcp', '127.0.0.1'),
            ('https://rebind.example/mcp', '10.0.0.5'),
            ('http://logs.example/mcp', '93.184.216.34'),
        ):
            with self.subTest(url), _resolves_to(ip):
                kept, refused = guard([_source(url)], private_ok=False)
                self.assertEqual(kept, [])
                self.assertEqual(refused[0]['name'], 'logs')

    def test_a_public_address_is_pinned_to_the_ip_judged(self):
        with _resolves_to('93.184.216.34'):
            kept, refused = guard([_source('https://logs.example/mcp')], private_ok=False)
        self.assertEqual((refused, kept[0]['pin']), ([], ('logs.example', '93.184.216.34')))

    def test_the_users_own_machine_dials_localhost_unpinned(self):
        kept, refused = guard([_source('http://localhost:8080/mcp')], private_ok=True)
        self.assertEqual((refused, kept[0]['pin']), ([], None))
        self.assertIsNone(urlguard.pin_for('http://localhost:8080/mcp', ()))


class ThePinnedClient(unittest.TestCase):
    def test_it_dials_the_judged_ip_by_name_and_follows_no_redirect(self):
        client = _default_client(pin=('logs.example', '93.184.216.34'))
        request = client.build_request('POST', 'https://logs.example/mcp')
        for hook in client.event_hooks['request']:
            asyncio.run(hook(request))
        self.assertEqual(request.url.host, '93.184.216.34')
        self.assertEqual(request.headers['host'], 'logs.example')
        self.assertEqual(request.extensions['sni_hostname'], 'logs.example')
        self.assertFalse(client.follow_redirects)
        self.assertFalse(client.trust_env)
        asyncio.run(client.aclose())


if __name__ == '__main__':
    unittest.main()
