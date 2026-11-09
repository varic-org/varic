"""Egress allowlist proxy tests (docs/CAGE_DESIGN.md §3.1, §3.2). The live netns egress
block is deferred to the Linux+Podman hard gate; here we unit-test the PURE filter logic —
CONNECT parsing, exact-match allowlist, the env override, and the 200/403/400 responses —
plus one real in-process tunnel/deny smoke over a loopback socket (no external network)."""

import os
import socket
import threading
from unittest import mock

from django.test import SimpleTestCase

from .. import egress_proxy as ep
from ..egress_proxy import (
    BLOCK_SENTINEL,
    DEFAULT_ALLOWLIST,
    AllowlistProxyServer,
    host_allowed,
    load_allowlist,
    parse_connect_host,
    screen_and_pin,
    screen_connect,
)


class ParseConnectHostTest(SimpleTestCase):
    def test_basic(self):
        self.assertEqual(
            parse_connect_host('CONNECT registry.npmjs.org:443 HTTP/1.1'),
            ('registry.npmjs.org', 443),
        )

    def test_default_port_443(self):
        self.assertEqual(parse_connect_host('CONNECT github.com HTTP/1.1'), ('github.com', 443))

    def test_host_is_lowercased(self):
        self.assertEqual(
            parse_connect_host('CONNECT Registry.NPMJS.org:443 HTTP/1.1'),
            ('registry.npmjs.org', 443),
        )

    def test_ipv6_brackets_stripped(self):
        self.assertEqual(parse_connect_host('CONNECT [::1]:8443 HTTP/1.1'), ('::1', 8443))

    def test_non_connect_method_is_none(self):
        self.assertIsNone(parse_connect_host('GET http://evil/ HTTP/1.1'))

    def test_garbage_is_none(self):
        self.assertIsNone(parse_connect_host('CONNECT'))
        self.assertIsNone(parse_connect_host(''))
        self.assertIsNone(parse_connect_host('CONNECT host:notaport HTTP/1.1'))
        self.assertIsNone(parse_connect_host('CONNECT :443 HTTP/1.1'))


class HostAllowedTest(SimpleTestCase):
    def test_exact_match_allowed(self):
        self.assertTrue(host_allowed('registry.npmjs.org', DEFAULT_ALLOWLIST))

    def test_non_allowlisted_denied(self):
        self.assertFalse(host_allowed('evil.example.com', DEFAULT_ALLOWLIST))

    def test_suffix_spoof_denied(self):
        # the whole point: no suffix/wildcard matching
        self.assertFalse(host_allowed('github.com.attacker.net', DEFAULT_ALLOWLIST))
        self.assertFalse(host_allowed('evil-github.com', DEFAULT_ALLOWLIST))
        self.assertFalse(host_allowed('registry.npmjs.org.evil.net', DEFAULT_ALLOWLIST))

    def test_case_insensitive(self):
        self.assertTrue(host_allowed('GitHub.com', DEFAULT_ALLOWLIST))


class AllowlistConfigTest(SimpleTestCase):
    def test_default_has_the_curated_hosts(self):
        for h in (
            'registry.npmjs.org',
            'registry.yarnpkg.com',
            'github.com',
            'objects.githubusercontent.com',
            'nodejs.org',
            'cdn.playwright.dev',
            'playwright.download.prss.microsoft.com',
        ):
            self.assertIn(h, DEFAULT_ALLOWLIST)

    def test_no_wildcards_in_default(self):
        for h in DEFAULT_ALLOWLIST:
            self.assertNotIn('*', h)

    def test_env_override_replaces_default(self):
        with mock.patch.dict(os.environ, {'VARIC_CAGE_EGRESS_ALLOWLIST': 'a.com, B.COM ,,'}):
            al = load_allowlist()
        self.assertEqual(al, frozenset({'a.com', 'b.com'}))  # replaces, lowercases, drops empties
        self.assertNotIn('registry.npmjs.org', al)

    def test_env_unset_returns_default(self):
        env = {k: v for k, v in os.environ.items() if k != 'VARIC_CAGE_EGRESS_ALLOWLIST'}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(load_allowlist(), DEFAULT_ALLOWLIST)

    def test_empty_env_returns_default(self):
        self.assertEqual(load_allowlist({'VARIC_CAGE_EGRESS_ALLOWLIST': '   '}), DEFAULT_ALLOWLIST)

    def test_wildcard_entries_are_dropped(self):
        """A '*' entry must never enter the allowlist — matching is exact-only, and a wildcard
        literal must not become live if a future refactor adds suffix matching."""
        al = load_allowlist({'VARIC_CAGE_EGRESS_ALLOWLIST': '*.evil.com, good.com, *'})
        self.assertEqual(al, frozenset({'good.com'}))
        self.assertNotIn('*.evil.com', al)


class ScreenConnectTest(SimpleTestCase):
    def test_allowed_host_yields_200(self):
        ok, host, port, resp = screen_connect(
            'CONNECT registry.npmjs.org:443 HTTP/1.1', DEFAULT_ALLOWLIST
        )
        self.assertTrue(ok)
        self.assertEqual((host, port), ('registry.npmjs.org', 443))
        self.assertIn(b'200 Connection Established', resp)

    def test_blocked_host_yields_403_with_sentinel_and_hostname(self):
        ok, host, port, resp = screen_connect(
            'CONNECT evil.example.com:443 HTTP/1.1', DEFAULT_ALLOWLIST
        )
        self.assertFalse(ok)
        self.assertEqual(host, 'evil.example.com')
        self.assertIn(b'403 Forbidden', resp)
        self.assertIn(BLOCK_SENTINEL.encode(), resp)  # classifier hook
        self.assertIn(b'evil.example.com', resp)  # names the host for the human

    def test_unparseable_yields_400(self):
        ok, host, port, resp = screen_connect('GET / HTTP/1.1', DEFAULT_ALLOWLIST)
        self.assertFalse(ok)
        self.assertIsNone(host)
        self.assertIn(b'400 Bad Request', resp)

    def test_non_443_port_denied_even_for_allowlisted_host(self):
        for bad in (22, 80, 3306, 6379, 8080):
            ok, host, port, resp = screen_connect(
                f'CONNECT registry.npmjs.org:{bad} HTTP/1.1', DEFAULT_ALLOWLIST
            )
            self.assertFalse(ok, f'port {bad} should be denied')
            self.assertIn(b'403 Forbidden', resp)
            self.assertIn(b'443 only', resp)

    def test_raw_metadata_ip_connect_denied(self):
        # a raw-IP CONNECT (cloud metadata / RFC1918) is not on the allowlist → 403
        for target in ('169.254.169.254', '127.0.0.1', '10.0.0.5', '[fd00::1]'):
            ok, host, port, resp = screen_connect(
                f'CONNECT {target}:443 HTTP/1.1', DEFAULT_ALLOWLIST
            )
            self.assertFalse(ok, f'{target} should be denied')
            self.assertIn(b'403 Forbidden', resp)


class DnsRebindScreenTest(SimpleTestCase):
    """§ DNS-rebind/SSRF: even an ALLOWLISTED host must be rejected if it resolves to an internal
    address. screen_and_pin reuses the Slice-A urlguard, so the address screened is the one dialed."""

    def _addrinfo(self, ip):
        family = socket.AF_INET6 if ':' in ip else socket.AF_INET
        return [(family, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', (ip, 0))]

    def test_allowlisted_host_resolving_to_metadata_ip_is_rejected(self):
        with mock.patch(
            'devtools.urlguard.socket.getaddrinfo', return_value=self._addrinfo('169.254.169.254')
        ):
            with self.assertRaises(ValueError):  # UrlGuardError subclasses ValueError
                screen_and_pin('registry.npmjs.org')

    def test_allowlisted_host_resolving_to_rfc1918_is_rejected(self):
        with mock.patch(
            'devtools.urlguard.socket.getaddrinfo', return_value=self._addrinfo('10.1.2.3')
        ):
            with self.assertRaises(ValueError):
                screen_and_pin('github.com')

    def test_public_ip_is_pinned_and_returned(self):
        with mock.patch(
            'devtools.urlguard.socket.getaddrinfo', return_value=self._addrinfo('140.82.112.3')
        ):
            self.assertEqual(screen_and_pin('github.com'), '140.82.112.3')

    def test_handler_denies_rebind_to_internal(self):
        """End-to-end: an allowlisted host whose DNS answers an internal IP gets a 403, not a tunnel.
        Connect BEFORE patching getaddrinfo — urlguard's `socket` is the global module, so the mock
        would otherwise hijack the client's own create_connection."""
        proxy = AllowlistProxyServer(('127.0.0.1', 0), frozenset({'rebind.test'}))
        threading.Thread(target=proxy.serve_forever, daemon=True).start()
        self.addCleanup(proxy.shutdown)
        c = socket.create_connection(('127.0.0.1', proxy.server_address[1]), timeout=5)
        with mock.patch(
            'devtools.urlguard.socket.getaddrinfo', return_value=self._addrinfo('10.9.9.9')
        ):
            c.sendall(b'CONNECT rebind.test:443 HTTP/1.1\r\n\r\n')
            resp = c.recv(1024)
        c.close()
        self.assertIn(b'403 Forbidden', resp)
        self.assertIn(b'blocked address', resp)


class LiveTunnelSmokeTest(SimpleTestCase):
    """One real socket round-trip over loopback (no external network): an allowlisted host
    tunnels to a local echo upstream; a non-allowlisted host gets a 403. Proves the handler
    wiring, not the netns (that's the live gate)."""

    def _start_echo(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(('127.0.0.1', 0))
        srv.listen(1)

        def echo():
            try:
                conn, _ = srv.accept()
                with conn:
                    while True:
                        data = conn.recv(4096)
                        if not data:
                            break
                        conn.sendall(data)
            except OSError:
                pass

        threading.Thread(target=echo, daemon=True).start()
        self.addCleanup(srv.close)
        return srv.getsockname()[1]

    def _start_proxy(self, allowlist):
        proxy = AllowlistProxyServer(('127.0.0.1', 0), allowlist)
        threading.Thread(target=proxy.serve_forever, daemon=True).start()
        self.addCleanup(proxy.shutdown)
        return proxy.server_address[1]

    def test_allowed_host_tunnels_bytes(self):
        # This smoke exercises the TUNNEL PLUMBING only; the port-443 restriction and the
        # DNS-rebind screen (both loopback-hostile) are unit-tested elsewhere, so patch them out
        # for the local echo on a random port.
        echo_port = self._start_echo()
        pport = self._start_proxy(frozenset({'127.0.0.1'}))
        with (
            mock.patch.object(ep, 'ALLOWED_PORTS', frozenset({echo_port})),
            mock.patch.object(ep, 'screen_and_pin', return_value='127.0.0.1'),
        ):
            c = socket.create_connection(('127.0.0.1', pport), timeout=5)
            c.sendall(f'CONNECT 127.0.0.1:{echo_port} HTTP/1.1\r\n\r\n'.encode())
            self.assertIn(b'200 Connection Established', c.recv(1024))
            c.sendall(b'ping')
            self.assertEqual(c.recv(1024), b'ping')  # tunnelled to the echo upstream
            c.close()

    def test_blocked_host_gets_403(self):
        pport = self._start_proxy(DEFAULT_ALLOWLIST)
        c = socket.create_connection(('127.0.0.1', pport), timeout=5)
        c.sendall(b'CONNECT blocked.example.com:443 HTTP/1.1\r\n\r\n')
        resp = c.recv(1024)
        self.assertIn(b'403 Forbidden', resp)
        self.assertIn(BLOCK_SENTINEL.encode(), resp)
        c.close()
