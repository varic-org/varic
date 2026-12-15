"""SSRF guard tests (the §15.6 table, verbatim).

`devtools.urlguard.socket.getaddrinfo` is patched everywhere — no network.
Literal IPs must be screened WITHOUT DNS (the mock must stay uncalled).
"""

import socket
from unittest.mock import patch

from django.test import SimpleTestCase

from .. import urlguard
from ..urlguard import UrlGuardError, check_host, validate_url


def _addrinfo(*ips):
    """Build a getaddrinfo return for the given ip strings (v4 and v6 mixed)."""
    infos = []
    for ip in ips:
        if ':' in ip:
            infos.append((socket.AF_INET6, socket.SOCK_STREAM, 6, '', (ip, 0, 0, 0)))
        else:
            infos.append((socket.AF_INET, socket.SOCK_STREAM, 6, '', (ip, 0)))
    return infos


class UrlGuardTests(SimpleTestCase):
    def _patch_dns(self, *ips):
        """Patch devtools.urlguard.socket.getaddrinfo to return _addrinfo(*ips)."""
        patcher = patch('devtools.urlguard.socket.getaddrinfo', return_value=_addrinfo(*ips))
        mock = patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    def test_public_host_passes(self):
        self._patch_dns('93.184.216.34')
        validate_url('https://example.com')

    def test_schemes_rejected(self):
        dns = self._patch_dns('93.184.216.34')
        for url in (
            'ftp://example.com',
            'file:///etc/passwd',
            'javascript:alert(1)',
            'data:text/html,x',
        ):
            with self.assertRaises(UrlGuardError):
                validate_url(url)
        dns.assert_not_called()

    def test_userinfo_rejected(self):
        dns = self._patch_dns('93.184.216.34')
        with self.assertRaises(UrlGuardError):
            validate_url('https://user:pass@site.com')
        dns.assert_not_called()

    def test_localhost_rejected(self):
        self._patch_dns('127.0.0.1')
        with self.assertRaises(UrlGuardError):
            validate_url('http://localhost')

    def test_literal_loopback_rejected_without_dns(self):
        dns = self._patch_dns('93.184.216.34')
        for ip in ('127.0.0.1', '127.8.8.8', '0.0.0.0'):
            with self.assertRaises(UrlGuardError):
                validate_url(f'http://{ip}')
        dns.assert_not_called()

    def test_literal_v6_loopback_and_unspecified(self):
        for ip in ('http://[::1]', 'http://[::]'):
            with self.assertRaises(UrlGuardError):
                validate_url(ip)

    def test_metadata_ip_rejected(self):
        with self.assertRaises(UrlGuardError):
            validate_url('http://169.254.169.254')
        self._patch_dns('169.254.169.254')
        with self.assertRaises(UrlGuardError):
            validate_url('http://metadata.google.internal')

    def test_private_v4_ranges(self):
        for ip in ('10.0.0.1', '172.16.0.1', '172.31.255.255', '192.168.1.1'):
            with self.assertRaises(UrlGuardError):
                validate_url(f'http://{ip}')
        validate_url('http://172.32.0.1')

    def test_special_v4_ranges(self):
        for ip in ('100.64.0.1', '198.18.0.1', '224.0.0.1', '240.0.0.1'):
            with self.assertRaises(UrlGuardError):
                validate_url(f'http://{ip}')

    def test_v6_private_ranges(self):
        for ip in ('[fc00::1]', '[fd12::1]', '[fe80::1]', '[::ffff:10.0.0.1]', '[64:ff9b::a00:1]'):
            with self.assertRaises(UrlGuardError):
                validate_url(f'http://{ip}')

    def test_decimal_ip_encoding_caught_by_resolver(self):
        self._patch_dns('127.0.0.1')
        with self.assertRaises(UrlGuardError):
            validate_url('http://2130706433')

    def test_mixed_public_private_answers_rejected(self):
        self._patch_dns('93.184.216.34', 'fd00::1')
        with self.assertRaises(UrlGuardError):
            validate_url('https://dual.example')

    def test_nxdomain_rejected(self):
        with patch('devtools.urlguard.socket.getaddrinfo', side_effect=socket.gaierror('NXDOMAIN')):
            with self.assertRaises(UrlGuardError) as cm:
                validate_url('http://nonexistent.com')
            self.assertIn('resolve', str(cm.exception))

    def test_empty_answer_rejected(self):
        self._patch_dns()
        with self.assertRaises(UrlGuardError) as cm:
            validate_url('http://emptyanswer.com')
        self.assertIn('resolve', str(cm.exception))

    def test_resolve_false_literal_screened(self):
        dns = self._patch_dns('10.0.0.1')
        with self.assertRaises(UrlGuardError):
            validate_url('http://192.168.1.1', resolve=False)
        validate_url('https://any-domain.example', resolve=False)
        dns.assert_not_called()

    def test_check_host_redirect_hop(self):
        self._patch_dns('10.0.0.1')
        with self.assertRaises(UrlGuardError):
            check_host('internal.example')

    def test_garbage_url_rejected(self):
        for url in ('http://exa mple.com:notaport/', 'http://site.com:abc/'):
            with self.assertRaises(UrlGuardError):
                validate_url(url)

    def test_v4_compat_embedded_private_rejected(self):
        # IPv4-compatible ::a.b.c.d — the embedded v4 is screened, without DNS.
        dns = self._patch_dns('93.184.216.34')
        for host in ('[::10.0.0.1]', '[::127.0.0.1]', '[::169.254.169.254]'):
            with self.assertRaises(UrlGuardError):
                validate_url(f'http://{host}')
        validate_url('http://[::93.184.216.34]')  # embedded PUBLIC v4 passes
        dns.assert_not_called()

    def test_6to4_embedded_private_rejected(self):
        # 6to4 2002::/16 — the v4 lives in bits 16..48.
        dns = self._patch_dns('93.184.216.34')
        for host in (
            '[2002:a00:1::1]',  # 10.0.0.1
            '[2002:c0a8:101::]',  # 192.168.1.1
            '[2002:a9fe:a9fe::]',
        ):  # 169.254.169.254
            with self.assertRaises(UrlGuardError):
                validate_url(f'http://{host}')
        validate_url('http://[2002:5db8:d822::]')  # embedded 93.184.216.34 passes
        dns.assert_not_called()

    def test_overlong_url_rejected(self):
        self._patch_dns('93.184.216.34')
        with self.assertRaises(UrlGuardError) as cm:
            validate_url('https://example.com/' + 'a' * 500)
        self.assertIn('500', str(cm.exception))
        validate_url('https://example.com/' + 'a' * (500 - len('https://example.com/')))

    # ── resolve_and_screen — the capture-side DNS-rebinding pin (§15.10 S1) ──

    def test_resolve_and_screen_returns_vetted_ips(self):
        ips = ['93.184.216.34', '2606:2800:220:1:248:1893:25c8:1946']
        self._patch_dns(*ips)
        self.assertEqual(urlguard.resolve_and_screen('example.com'), ips)

    def test_resolve_and_screen_literal_without_dns(self):
        dns = self._patch_dns('10.0.0.1')
        self.assertEqual(urlguard.resolve_and_screen('93.184.216.34'), ['93.184.216.34'])
        dns.assert_not_called()

    def test_resolve_and_screen_private_answer_raises(self):
        self._patch_dns('10.0.0.1')
        with self.assertRaises(UrlGuardError):
            urlguard.resolve_and_screen('internal.example')

    def test_resolve_and_screen_any_bad_answer_rejects(self):
        # ALL answers are screened — one metadata answer rejects the whole host.
        self._patch_dns('93.184.216.34', '169.254.169.254')
        with self.assertRaises(UrlGuardError):
            urlguard.resolve_and_screen('rebind.example')

    def test_canonical_host_punycodes_idn(self):
        # M3: the pin + the screen must use the SAME punycode Chromium resolves.
        self.assertEqual(urlguard.canonical_host('bücher.example'), 'xn--bcher-kva.example')

    def test_canonical_host_strips_trailing_dot_and_brackets(self):
        self.assertEqual(urlguard.canonical_host('example.com.'), 'example.com')
        self.assertEqual(urlguard.canonical_host('[::1]'), '::1')

    def test_canonical_host_passes_ascii_and_literals_through(self):
        self.assertEqual(urlguard.canonical_host('site.example'), 'site.example')
        self.assertEqual(urlguard.canonical_host('93.184.216.34'), '93.184.216.34')

    def test_canonical_host_empty_raises(self):
        with self.assertRaises(UrlGuardError):
            urlguard.canonical_host('   ')


class OAuthEndpointOnAllowedHost(SimpleTestCase):
    """R797: a source's sign-in may reach the operator's allowlist; an origin claim never does."""

    def setUp(self):
        from credentials_core import private_reach

        self.reach = private_reach
        for patcher in (
            patch.object(private_reach, '_installed', private_reach.load('10.20.0.0/16', ())),
            patch('devtools.urlguard.socket.getaddrinfo', return_value=_addrinfo('10.20.3.4')),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_the_sign_in_screen_pins_an_allowed_address(self):
        self.assertEqual(
            urlguard.resolve_and_screen('sso.corp.example', allowlist=True), ['10.20.3.4']
        )

    def test_an_unlisted_one_is_refused_by_code(self):
        with self.assertRaises(UrlGuardError) as caught:
            urlguard.resolve_and_screen('10.21.0.1', allowlist=True)
        self.assertEqual(caught.exception.reason, self.reach.NOT_LISTED)

    def test_the_strict_screen_and_origin_claims_ignore_the_list(self):
        from ..origin_claim import refusal_copy

        with self.assertRaises(UrlGuardError) as caught:
            urlguard.resolve_and_screen('sso.corp.example')
        self.assertEqual(caught.exception.reason, urlguard.INTERNAL)
        with self.assertRaises(UrlGuardError) as claim:
            validate_url('http://10.20.3.4:8000', resolve=False)
        self.assertIn(
            'http://localhost:8000', refusal_copy('http://10.20.3.4:8000', claim.exception)
        )
