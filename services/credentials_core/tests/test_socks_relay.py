"""The SOCKS5 relay a cloud project's MongoDB child is sent through (`socks_relay`, R833).

Run from services/:
    python -m unittest credentials_core.tests.test_socks_relay -v

Real sockets on loopback, a stdlib SOCKS5 client written here. Pinned: every CONNECT is
judged by `urlguard.judge_host` — loopback, link-local (169.254.169.254) and RFC1918 are
refused with the R797 sentence unless the operator's allowlist names a private range
(loopback and link-local never); the refusal is kept for the run; only a client holding the
relay's own username and password gets as far as a CONNECT; an allowed CONNECT pipes bytes.
"""

import ipaddress
import socket
import struct
import threading
import unittest
from unittest import mock

from credentials_core import private_reach, urlguard
from credentials_core.socks_relay import SocksRelay


def _connect(relay, host, port, user=None, password=None):
    """`(reply code or None when auth failed, socket)`."""
    sock = socket.socket()  # not create_connection: a test patches that for the relay's dial
    sock.settimeout(5)
    sock.connect(('127.0.0.1', relay.port))
    sock.sendall(b'\x05\x01\x02')
    assert sock.recv(2) == b'\x05\x02'
    user = (user or relay.username).encode()
    password = (password or relay.password).encode()
    sock.sendall(bytes((1, len(user))) + user + bytes((len(password),)) + password)
    if sock.recv(2) != b'\x01\x00':
        return None, sock
    try:
        address = b'\x01' + socket.inet_aton(host)
    except OSError:
        address = b'\x03' + bytes((len(host),)) + host.encode()
    sock.sendall(b'\x05\x01\x00' + address + struct.pack('!H', port))
    return sock.recv(10)[1], sock


def _resolving(*addresses):
    infos = [(2, 1, 6, '', (a, 0)) for a in addresses]
    return mock.patch.object(urlguard.socket, 'getaddrinfo', return_value=infos)


class _Allow:
    def __init__(self, cidr):
        self.policy = private_reach.Policy([(ipaddress.ip_network(cidr), ())])

    def __enter__(self):
        self.previous = private_reach.install(self.policy)

    def __exit__(self, *exc):
        private_reach.install(self.previous or private_reach.EMPTY)


class Judged(unittest.TestCase):
    def setUp(self):
        self.relay = SocksRelay()
        self.addCleanup(self.relay.close)
        self.addCleanup(private_reach.install, private_reach.current())
        private_reach.install(private_reach.EMPTY)

    def test_internal_addresses_are_refused(self):
        for host, address in (
            ('127.0.0.1', '127.0.0.1'),
            ('169.254.169.254', '169.254.169.254'),
            ('10.1.2.3', '10.1.2.3'),
            ('member.example', '192.168.1.5'),  # a replica-set member's name, resolved here
        ):
            with self.subTest(host=host), _resolving(address):
                code, sock = _connect(self.relay, host, 27017)
                sock.close()
                self.assertEqual(code, 2)  # connection not allowed by ruleset
        self.assertEqual(len(self.relay.refusals), 4)
        self.assertIn('private network', self.relay.refusals[2])

    def test_an_allowlisted_private_range_is_dialled(self):
        dialled = []

        def fake_dial(address, timeout):
            dialled.append(address)
            raise OSError('not really')

        with (
            _Allow('10.0.0.0/8'),
            _resolving('10.1.2.3'),
            mock.patch('socket.create_connection', fake_dial),
        ):
            code, sock = _connect(self.relay, 'db.internal', 27017)
        sock.close()
        self.assertEqual(dialled, [('10.1.2.3', 27017)])  # the judged address, not a re-lookup
        self.assertEqual(code, 4)  # unreachable, not refused
        self.assertEqual(self.relay.refusals, [])

    def test_loopback_and_metadata_stay_refused_even_when_listed(self):
        with _Allow('10.0.0.0/8'), _resolving('169.254.169.254'):
            code, sock = _connect(self.relay, 'metadata.example', 80)
        sock.close()
        self.assertEqual(code, 2)
        self.assertIn('never connects there', self.relay.refusals[0])

    def test_a_wrong_password_never_reaches_connect(self):
        judged = []
        self.relay.judge = lambda host: judged.append(host) or ('no', ())
        code, sock = _connect(self.relay, '93.184.216.34', 27017, password='guess')
        sock.close()
        self.assertIsNone(code)
        self.assertEqual(judged, [])

    def test_no_auth_method_is_turned_away(self):
        sock = socket.create_connection(('127.0.0.1', self.relay.port), timeout=5)
        sock.sendall(b'\x05\x01\x00')
        self.assertEqual(sock.recv(2), b'\x05\xff')
        sock.close()


class Piped(unittest.TestCase):
    def test_an_allowed_connect_carries_bytes_both_ways(self):
        server = socket.create_server(('127.0.0.1', 0))
        self.addCleanup(server.close)

        def echo():
            conn, _ = server.accept()
            conn.sendall(conn.recv(5).upper())
            conn.close()

        threading.Thread(target=echo, daemon=True).start()
        # A judge that allows the loopback echo server: the policy itself never would.
        relay = SocksRelay(judge=lambda host: (None, ('127.0.0.1',)))
        self.addCleanup(relay.close)
        code, sock = _connect(relay, 'echo.example', server.getsockname()[1])
        self.assertEqual(code, 0)
        sock.sendall(b'hello')
        self.assertEqual(sock.recv(5), b'HELLO')
        sock.close()

    def test_close_stops_accepting(self):
        relay = SocksRelay()
        relay.close()
        with self.assertRaises(OSError):
            socket.create_connection(('127.0.0.1', relay.port), timeout=1)
