"""A SOCKS5 relay on 127.0.0.1 that judges every address a child process asks it to reach.

WHY. A program Varic runs for a cloud project (MongoDB's own server, its own driver) does its
own DNS and follows whatever members a replica set advertises — so a judged seed host is not
enough: a hostile server can name 127.0.0.1 or 169.254.169.254 as a member and the driver would
dial it. Pointed at this relay (`proxyHost`/`proxyPort` in its connection string), the child
reaches nothing except through `judge(host)` — `urlguard.judge_host` by default, the R797/R824
rule Postgres is held to — and the relay dials the first judged address, so a name is resolved
once, here, and cannot be re-pointed between the judgement and the connection.

ONLY OUR CHILD CAN USE IT. It listens on loopback, on a port the OS picks, and asks for a
username and password minted per relay (RFC 1929); anything else is turned away before a CONNECT
is read. Only CONNECT is served (no BIND, no UDP).

A REFUSAL IS KEPT, NOT ONLY ANSWERED. The child sees "connection not allowed" and reports a
timeout of its own; `refusals` holds the sentence the judge gave, so the run can say WHY.
"""

import secrets
import socket
import struct
import threading

from . import urlguard

_VER, _USERPASS, _NO_METHOD = 5, 2, 0xFF
_CONNECT = 1
_OK, _NOT_ALLOWED, _HOST_UNREACHABLE, _NOT_SUPPORTED = 0, 2, 4, 7
DIAL_SECONDS = 10.0


class SocksRelay:
    def __init__(self, judge=urlguard.judge_host):
        self.judge = judge
        self.username = secrets.token_urlsafe(12)
        self.password = secrets.token_urlsafe(24)
        self.refusals = []
        self._socks = set()
        self._lock = threading.Lock()
        self._server = socket.create_server(('127.0.0.1', 0))
        self.port = self._server.getsockname()[1]
        self._closed = False
        threading.Thread(target=self._accept, name='socks-relay', daemon=True).start()

    def close(self):
        with self._lock:
            self._closed = True
            live, self._socks = self._socks, set()
        for sock in (self._server, *live):
            _shut(sock)

    def _track(self, sock):
        with self._lock:
            if self._closed:
                _shut(sock)
                return False
            self._socks.add(sock)
            return True

    def _accept(self):
        while True:
            try:
                client, _ = self._server.accept()
            except OSError:
                return  # closed
            if self._track(client):
                threading.Thread(target=self._serve, args=(client,), daemon=True).start()

    def _serve(self, client):
        try:
            upstream = self._handshake(client)
        except (OSError, ValueError):
            upstream = None
        if upstream is None:
            _shut(client)
            return
        threading.Thread(target=_pipe, args=(upstream, client), daemon=True).start()
        _pipe(client, upstream)

    def _handshake(self, client):
        client.settimeout(DIAL_SECONDS)
        ver, count = _read(client, 2)
        if ver != _VER or _USERPASS not in _read(client, count):
            client.sendall(bytes((_VER, _NO_METHOD)))
            return None
        client.sendall(bytes((_VER, _USERPASS)))
        _, size = _read(client, 2)
        user = _read(client, size)
        password = _read(client, _read(client, 1)[0])
        ok = secrets.compare_digest(user, self.username.encode()) & secrets.compare_digest(
            password, self.password.encode()
        )
        client.sendall(b'\x01' + (b'\x00' if ok else b'\x01'))
        if not ok:
            return None
        _, cmd, _, kind = _read(client, 4)
        if kind == 1:
            host = socket.inet_ntoa(_read(client, 4))
        elif kind == 3:
            host = _read(client, _read(client, 1)[0]).decode('idna')
        elif kind == 4:
            host = socket.inet_ntop(socket.AF_INET6, _read(client, 16))
        else:
            return _reply(client, _NOT_SUPPORTED)
        port = struct.unpack('!H', _read(client, 2))[0]
        if cmd != _CONNECT:
            return _reply(client, _NOT_SUPPORTED)
        why, addresses = self.judge(host)
        if why:
            self.refusals.append(why)
            return _reply(client, _NOT_ALLOWED)
        try:
            upstream = socket.create_connection((addresses[0], port), timeout=DIAL_SECONDS)
        except OSError:
            return _reply(client, _HOST_UNREACHABLE)
        if not self._track(upstream):
            return None
        upstream.settimeout(None)
        client.settimeout(None)
        _reply(client, _OK)
        return upstream


def _reply(client, code):
    client.sendall(bytes((_VER, code, 0, 1)) + socket.inet_aton('0.0.0.0') + b'\x00\x00')


def _read(sock, n):
    data = b''
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk:
            raise ValueError('closed mid-handshake')
        data += chunk
    return data


def _pipe(src, dst):
    try:
        while chunk := src.recv(65536):
            dst.sendall(chunk)
    except OSError:
        pass
    finally:
        _shut(src)
        _shut(dst)


def _shut(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    sock.close()
