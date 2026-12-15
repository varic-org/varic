"""The operator's private-network allowlist (R797).

Run from services/:
    python -m unittest credentials_core.tests.test_private_reach -v
"""

import inspect
import ipaddress
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from .. import private_reach as pr


class ParseTheOperatorList(unittest.TestCase):
    def test_cidrs_and_single_addresses_v4_and_v6_comma_or_space_separated(self):
        nets = pr.parse(' 10.20.0.0/16, 100.64.0.0/10  192.168.7.9\nfd12::/64,10.20.0.0/16 ')
        self.assertEqual(
            [str(n) for n in nets], ['10.20.0.0/16', '100.64.0.0/10', '192.168.7.9/32', 'fd12::/64']
        )

    def test_unset_or_empty_is_the_empty_policy(self):
        for raw in (None, '', '  , '):
            with self.subTest(raw=raw):
                self.assertIs(pr.load(raw, discovered=()), pr.EMPTY)
        self.assertEqual(pr.EMPTY.refused('10.0.0.1'), pr.NO_LIST)

    def test_a_bad_entry_is_named_with_why(self):
        for raw, why in (
            ('10.0.0.0/8, qa-db.corp.example', 'host name'),
            ('10.0.0.0/8;x', 'not an IP address or CIDR'),
            ('10.0.0.0/8_x', 'not an IP address or CIDR'),
            ('10.0.0.0/33', 'not an IP address or CIDR'),
            ('fd12::zz', 'not an IP address or CIDR'),
            ('10.20.0.1/16', 'write 10.20.0.0/16 instead'),
            ('::ffff:10.0.0.0/104', 'IPv4 written as IPv6'),
            ('::ffff:0:10.0.0.0/104', 'IPv4 written as IPv6'),
            ('::10.0.0.5', 'IPv4 written as IPv6'),
            ('64:ff9b::10.20.0.0/112', 'IPv4 written as IPv6'),
            ('2002:a14::/32', 'IPv4 written as IPv6'),
            ('2001:0:a14::/48', 'IPv4 written as IPv6'),
        ):
            with self.subTest(raw=raw), self.assertRaises(pr.BadEntry) as caught:
                pr.load(raw, discovered=())
            self.assertIn(why, str(caught.exception))
            self.assertIn(pr.ENV, str(caught.exception))

    def test_a_v6_range_that_only_spells_ipv4_is_not_misread_as_never(self):
        self.assertEqual([str(n) for n in pr.parse('fd12::/64')], ['fd12::/64'])


class NeverAllowableWinsInsideAnAllowedRange(unittest.TestCase):
    def test_an_overlapping_entry_is_kept_with_the_never_set_carved_out(self):
        policy = pr.load('100.64.0.0/10, 172.16.0.0/12', discovered=['172.18.0.0/16'])
        self.assertEqual(
            [(str(net), [str(c) for c in cut]) for net, cut in policy.entries],
            [
                ('100.64.0.0/10', ['100.100.100.100/32', '100.100.100.200/32']),
                ('172.16.0.0/12', ['172.18.0.0/16']),
            ],
        )
        self.assertIsNone(policy.refused('100.101.1.2'))
        for ip in ('100.100.100.200', '100.100.100.100', '172.18.0.5'):
            with self.subTest(ip=ip):
                self.assertEqual(policy.refused(ip), pr.NEVER)

    def test_carve_outs_are_logged_once_per_process(self):
        policy = pr.load('100.64.0.0/10', discovered=())
        self.enterContext(mock.patch.object(pr, '_installed', None))
        self.enterContext(mock.patch.object(pr, '_logged', set()))
        with self.assertLogs(pr.log, 'WARNING') as said:
            pr.install(policy)
        self.assertEqual(len(said.records), 1)
        with self.assertNoLogs(pr.log, 'WARNING'):
            pr.install(pr.load('100.64.0.0/10', discovered=()))

    def test_an_entry_wholly_inside_the_never_set_stops_startup(self):
        for raw, found in (
            ('169.254.169.254', ()),
            ('127.0.0.0/16', ()),
            ('100.100.100.100', ()),
            ('172.18.0.0/24', ['172.18.0.0/16']),
            ('10.0.0.7', ['10.0.0.7/32']),
        ):
            with self.subTest(raw=raw), self.assertRaises(pr.BadEntry) as caught:
                pr.load(raw, discovered=found)
            self.assertIn('never connects', str(caught.exception))

    def test_unlisted_private_is_refused_by_code(self):
        policy = pr.load('10.20.0.0/16', discovered=())
        self.assertIsNone(policy.refused('10.20.9.9'))
        self.assertIsNone(policy.refused('::ffff:10.20.9.9'))
        self.assertEqual(policy.refused('10.21.0.1'), pr.NOT_LISTED)
        self.assertEqual(policy.refused('not-an-ip'), pr.NOT_LISTED)


class TheHostCliChecksTheListFirst(unittest.TestCase):
    """Live (test server): a bad list on the app server was a raw traceback from `varic start`.
    The CLI asks the backend image this module first; the answer is one line."""

    def check(self, raw, public_ip=''):
        services = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as home:
            env = {
                'PATH': os.environ['PATH'],
                'HOME': home,
                'PYTHONPATH': str(services),
                pr.ENV: raw,
                pr.PUBLIC_IP_ENV: public_ip,
            }
            return subprocess.run(
                [sys.executable, '-m', 'credentials_core.private_reach'],
                cwd=home, env=env, capture_output=True, text=True, timeout=60,
            )  # fmt: skip

    def test_a_bad_entry_is_one_line_naming_it_and_a_failing_exit(self):
        done = self.check('10.20.0.0/16, 10.0.0.0/8;x')
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stderr.strip().count('\n'), 0, done.stderr)
        self.assertIn("'10.0.0.0/8;x' is not an IP address or CIDR", done.stderr)
        self.assertNotIn('Traceback', done.stderr)

    def test_a_good_list_passes_quietly(self):
        done = self.check('10.20.0.0/16')
        self.assertEqual((done.returncode, done.stderr), (0, ''))

    def test_a_private_public_ip_stops_it_too(self):
        done = self.check('', public_ip='10.0.0.4')
        self.assertEqual(done.returncode, 1)
        self.assertIn("VARIC_PUBLIC_IP: '10.0.0.4' is not a public IP address.", done.stderr)


class WhatAboutShows(unittest.TestCase):
    """R797 items 8, 9: the entries with their carve-outs, and a public IP that is one."""

    def test_each_entry_with_what_was_carved_out_of_it(self):
        policy = pr.load('100.64.0.0/10, 10.20.0.0/16', discovered=['10.20.0.9/32'])
        self.assertEqual(
            policy.describe(),
            [
                {'cidr': '100.64.0.0/10', 'except': ['100.100.100.100/32', '100.100.100.200/32']},
                {'cidr': '10.20.0.0/16', 'except': ['10.20.0.9/32']},
            ],
        )
        self.assertEqual(pr.EMPTY.describe(), [])

    def test_the_public_ip_must_be_public(self):
        self.assertEqual(pr.public_ip(' 93.184.216.34 '), '93.184.216.34')
        self.assertEqual(pr.public_ip('2606:4700::1111'), '2606:4700::1111')
        self.assertEqual(pr.public_ip(''), '')
        # Any spelling of a v6 is accepted and shown in its shortest form.
        self.assertEqual(pr.public_ip('2001:4860:4860:0::8888'), '2001:4860:4860::8888')
        # A v4 written as v6 is refused, private inside or not (verify: NAT64 of 10.0.0.1 showed in About).
        for raw in (
            '10.0.0.4',
            '100.64.1.1',
            '127.0.0.1',
            '169.254.169.254',
            'x.example',
            '1.2.3',
            '203.0.113.7',
            '64:ff9b::a00:1',
            '64:ff9b::c0a8:101',
            '::ffff:8.8.8.8',
            'fe80::1%eth0',
        ):
            with self.subTest(raw=raw), self.assertRaises(pr.BadEntry):
                pr.public_ip(raw)


class TheHostsOwnAddressesAreNeverAllowed(unittest.TestCase):
    """Live (test server): the backend container could not see its host's networks, so a broad
    list let the app dial the host's docker bridges and its own tailnet address. The host CLI
    hands them over in VARIC_HOST_NEVER."""

    HOST = '172.17.0.0/16,172.30.213.0/24,100.64.12.47/32,fd00:dead::1/128'

    def test_with_a_broad_list_every_host_address_is_never_allowed(self):
        policy = pr.load('172.16.0.0/12 100.64.0.0/10', discovered=(), host_never=self.HOST)
        for ip in ('172.17.0.1', '172.30.213.1', '100.64.12.47'):
            with self.subTest(ip=ip):
                self.assertEqual(policy.refused(ip), pr.NEVER)
        self.assertIsNone(policy.refused('100.101.2.3'))

    def test_it_is_read_from_the_environment(self):
        with mock.patch.dict(os.environ, {pr.HOST_ENV: '172.17.0.0/16'}):
            policy = pr.load('172.16.0.0/12', discovered=())
        self.assertEqual(policy.refused('172.17.0.1'), pr.NEVER)

    def test_a_malformed_entry_is_ignored_and_logged_never_widening(self):
        with self.assertLogs(pr.log, 'WARNING') as said:
            policy = pr.load(
                '172.16.0.0/12', discovered=(), host_never='nonsense, 172.17.0.0/16;x 172.18.0.0/16'
            )
        self.assertIn('nonsense', said.output[0])
        self.assertEqual(policy.refused('172.18.0.9'), pr.NEVER)
        self.assertIsNone(policy.refused('172.19.0.9'))


class EveryV4InV6SpellingIsJudgedAsItsV4(unittest.TestCase):
    """F2/F3: the same-host spellings unwrap to the v4 (one implementation, `netguard`);
    the translated ones (NAT64, local NAT64, 6to4, Teredo) leave the network and never pass."""

    def test_same_host_spellings_unwrap(self):
        policy = pr.load('10.20.0.0/16', discovered=())
        for raw in ('::ffff:10.20.9.9', '::ffff:0:10.20.9.9', '::10.20.9.9'):
            with self.subTest(raw=raw):
                self.assertIsNone(policy.refused(raw))
        for raw in ('::ffff:169.254.169.254', '::ffff:0:127.0.0.1', '::127.0.0.1'):
            with self.subTest(raw=raw):
                self.assertEqual(policy.refused(raw), pr.NEVER)

    def test_translated_spellings_of_an_allowed_address_are_never_allowed(self):
        policy = pr.load('10.20.0.0/16', discovered=())
        for raw in ('64:ff9b::a14:909', '64:ff9b:1::a14:909', '2002:a14:909::1',
                    '2001:0:4136:e378:8000:63bf:f5eb:f6f6'):  # fmt: skip
            with self.subTest(raw=raw):
                self.assertEqual(policy.refused(raw), pr.NEVER)
                self.assertFalse(pr.plain_http_ok([raw]))

    def test_the_unwrapping_is_netguards_not_a_copy(self):
        self.assertNotIn('0xFFFFFFFF', inspect.getsource(pr))


class PlainHttp(unittest.TestCase):
    """F6: plain http only when every address is allowed and none is public."""

    def test_allowed_private_only(self):
        policy = pr.load('10.20.0.0/16, 93.184.216.0/24', discovered=())
        with mock.patch.object(pr, '_installed', policy):
            self.assertTrue(pr.plain_http_ok(['10.20.3.4']))
            self.assertIsNone(policy.refused('93.184.216.34'))
            for found in ([], ['93.184.216.34'], ['10.20.3.4', '10.21.0.1'], ['x']):
                with self.subTest(found=found):
                    self.assertFalse(pr.plain_http_ok(found))


class TheCageFirewallDropsTheSameNeverSet(unittest.TestCase):
    def test_the_shell_never_list_is_the_python_v4_never_set(self):
        script = Path(__file__).resolve().parents[3] / 'infra/scripts/varic_cage_egress.sh'
        line = re.search(r'^NEVER="([^"]*)"$', script.read_text(), re.M)
        shell = {ipaddress.ip_network(n) for n in line.group(1).split()}
        self.assertEqual(shell, {n for n in pr.STATIC_NEVER if n.version == 4})
        self.assertIn(ipaddress.ip_network('255.255.255.255/32'), shell)


class TheRefusalCopy(unittest.TestCase):
    def test_a_host_that_is_not_plainly_a_host_is_not_echoed(self):
        for host in ('evil"><script>', 'a b', 'x' * 120, ''):
            with self.subTest(host=host):
                self.assertTrue(pr.refusal(pr.NOT_LISTED, host).startswith('That address '))

    def test_every_sentence_stays_under_200_characters(self):
        for code in pr.COPY:
            with self.subTest(code=code):
                self.assertLess(len(pr.refusal(code, 'a' * 60)), 200)
                self.assertLess(len(pr.refusal(code, 'qa.example')), 200)


class DiscoveryReadsThisMachine(unittest.TestCase):
    def _proc(self, name, text):
        path = os.path.join(self.tmp.name, name)
        with open(path, 'w') as fh:
            fh.write(text)
        return path

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_docker_networks_and_own_addresses_but_not_the_lan(self):
        route = self._proc(
            'route',
            'Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\n'
            'eth0\t00000000\t0100000A\t0003\t0\t0\t0\t00000000\n'
            'eth0\t0000000A\t00000000\t0001\t0\t0\t0\t00FFFFFF\n'
            'docker0\t000011AC\t00000000\t0001\t0\t0\t0\t0000FFFF\n'
            'br-1a2b\t00D51EAC\t00000000\t0001\t0\t0\t0\t00FFFFFF\n',
        )
        trie = self._proc(
            'fib_trie',
            'Main:\n  +-- 10.0.0.0/24 2 0 2\n     |-- 10.0.0.4\n        /32 host LOCAL\n',
        )
        routes = {str(n): i for i, n in pr._routes(route)}
        self.assertEqual(routes, {'10.0.0.1/32': 'eth0', '10.0.0.0/24': 'eth0',
                                  '172.17.0.0/16': 'docker0', '172.30.213.0/24': 'br-1a2b'})  # fmt: skip
        self.assertEqual(pr._local_v4(trie), {ipaddress.ip_network('10.0.0.4/32')})
        with (
            mock.patch.object(pr, '_routes', return_value=pr._routes(route)),
            mock.patch.object(pr, '_local_v4', return_value=pr._local_v4(trie)),
            mock.patch.object(pr, '_local_v6', return_value=set()),
            mock.patch.object(pr.os.path, 'exists', return_value=False),
        ):
            found = {str(n) for n in pr.discover()}
        self.assertEqual(found, {'10.0.0.4/32', '172.17.0.0/16', '172.30.213.0/24'})

    def test_in_a_container_its_networks_and_default_gateway_the_hosts_bridge(self):
        route = self._proc(
            'route',
            'Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\n'
            'eth0\t00000000\t010012AC\t0003\t0\t0\t0\t00000000\n'
            'eth0\t000012AC\t00000000\t0001\t0\t0\t0\t0000FFFF\n',
        )
        with (
            mock.patch.object(pr, '_routes', return_value=pr._routes(route)),
            mock.patch.object(pr, '_local_v4', return_value=set()),
            mock.patch.object(pr, '_local_v6', return_value=set()),
            mock.patch.object(pr.os.path, 'exists', return_value=True),
        ):
            found = {str(n) for n in pr.discover()}
        self.assertEqual(found, {'172.18.0.1/32', '172.18.0.0/16'})

    def test_on_a_worker_its_tailnet_and_vpn_addresses_are_its_own(self):
        trie = self._proc(
            'fib_trie',
            'Local:\n  +-- 100.64.12.47/32 host\n     |-- 100.64.12.47\n        /32 host LOCAL\n'
            '     |-- 10.147.17.4\n        /32 host LOCAL\n',
        )
        self.assertEqual(
            {str(n) for n in pr._local_v4(trie)}, {'100.64.12.47/32', '10.147.17.4/32'}
        )


if __name__ == '__main__':
    unittest.main()


class TheListsFingerprint(unittest.TestCase):
    """R824: About compares each worker's list with the app server's by this digest."""

    def test_the_same_list_gives_the_same_digest_whatever_each_server_carves_out(self):
        a = pr.load('10.20.0.0/16, 100.64.0.0/10', discovered=())
        b = pr.load('100.64.0.0/10 10.20.0.0/16', discovered=['10.20.0.9/32'])
        self.assertEqual(a.digest, b.digest)
        self.assertEqual(len(a.digest), 16)
        self.assertNotEqual(a.digest, pr.load('10.20.0.0/16', discovered=()).digest)
        self.assertEqual(pr.EMPTY.digest, '')
