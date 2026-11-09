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
        ):
            self.assertIsNotNone(netguard.blocked(ipaddress.ip_address(addr)), addr)

    def test_an_embedded_address_is_named_as_itself(self):
        self.assertEqual(str(netguard.blocked(ipaddress.ip_address('::ffff:10.0.0.1'))), '10.0.0.1')

    def test_public_addresses_pass(self):
        for addr in ('93.184.216.34', '2606:4700::1111', '::ffff:8.8.8.8'):
            self.assertIsNone(netguard.blocked(ipaddress.ip_address(addr)), addr)


if __name__ == '__main__':
    unittest.main()
