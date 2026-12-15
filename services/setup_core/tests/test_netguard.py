"""One blocklist for "is this address inside someone's network", shared by the backend's URL guard
and the setup agent's `read_url`.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_netguard -v
"""

from __future__ import annotations

import ipaddress
import unittest

from setup_core import netguard


class BlockedTest(unittest.TestCase):
    def test_internal_addresses_are_blocked(self):
        for addr in (
            '169.254.169.254',
            '10.1.2.3',
            '172.16.0.1',
            '192.168.1.1',
            '127.0.0.1',
            '100.64.0.1',
            '::1',
            'fe80::1',
            'fd00::1',
            '::ffff:169.254.169.254',
            '64:ff9b::a9fe:a9fe',
            '2002:a9fe:a9fe::',
            '64:ff9b:1::a9fe:a9fe',  # local-use NAT64
            '::ffff:0:a9fe:a9fe',  # SIIT IPv4-translated
            '2001:0:4136:e378:8000:63bf:3fff:fdd2',  # Teredo
            '100::1',
            '2001:db8::1',
        ):
            self.assertIsNotNone(netguard.blocked(ipaddress.ip_address(addr)), addr)

    def test_an_embedded_address_is_named_as_itself(self):
        self.assertEqual(str(netguard.blocked(ipaddress.ip_address('::ffff:10.0.0.1'))), '10.0.0.1')
        siit = ipaddress.ip_address('::ffff:0:a00:1')
        self.assertEqual(str(netguard.blocked(siit)), '10.0.0.1')

    def test_public_addresses_pass(self):
        for addr in (
            '93.184.216.34',
            '2606:4700::1111',
            '::ffff:8.8.8.8',
            '::ffff:0:808:808',
            '2001:4860::8888',
        ):
            self.assertIsNone(netguard.blocked(ipaddress.ip_address(addr)), addr)


class AllowedRangesAreNotInternal(unittest.TestCase):
    """R797: the worker's allowlist, handed in by the host agent; metadata is never allowed."""

    def setUp(self):
        netguard.allow_private(lambda ip: ip.startswith('10.20.'))
        self.addCleanup(netguard.allow_private, None)

    def test_an_allowed_address_is_not_internal_and_the_rest_still_are(self):
        self.assertEqual(netguard.reaches_internal('http://10.20.3.4:5432/'), ('', ''))
        self.assertEqual(netguard.reaches_internal('http://10.21.0.1/'), ('10.21.0.1', 'private'))
        self.assertEqual(netguard.internal('169.254.169.254'), 'metadata')

    def test_the_predicate_is_asked_about_the_spelling_dialled_not_its_v4(self):
        """F3: NAT64 of an allowed address goes through a translator; the predicate sees it."""
        seen = []
        netguard.allow_private(lambda ip: seen.append(ip) or ip == '10.20.3.4')
        self.assertEqual(netguard.internal('64:ff9b::a14:304'), 'private')
        self.assertEqual(seen, ['64:ff9b::a14:304'])

    def test_the_strict_blocklist_never_asks_it(self):
        self.assertIsNotNone(netguard.blocked(ipaddress.ip_address('10.20.3.4')))


class EmbeddedV4Test(unittest.TestCase):
    """The one v4-in-v6 unwrapping (`credentials_core.private_reach` reuses it)."""

    def test_every_spelling_unwraps_and_teredo_does_not(self):
        for raw in ('::ffff:10.1.2.3', '::ffff:0:10.1.2.3', '::10.1.2.3', '64:ff9b::a01:203',
                    '2002:a01:203::1'):  # fmt: skip
            with self.subTest(raw=raw):
                self.assertEqual(str(netguard.embedded_v4(ipaddress.ip_address(raw))), '10.1.2.3')
        for raw in ('10.1.2.3', '2001:0:4136:e378:8000:63bf:f5eb:f6f6', 'fd12::1'):
            with self.subTest(raw=raw):
                self.assertIsNone(netguard.embedded_v4(ipaddress.ip_address(raw)))


if __name__ == '__main__':
    unittest.main()
