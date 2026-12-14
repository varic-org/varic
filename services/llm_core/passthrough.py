"""The local pass-through a CLI dials instead of its vendor: `<url>/<token>/<path>` is forwarded
to the upstream the token was registered with, the real key's headers in place of whatever the
CLI sent, and the answer streamed back unchanged. One server per process, on 127.0.0.1 (`port`)
and, for a container on Linux, a unix socket (`unix_socket`).

A token registered with `tally=True` also adds up what each call's answer says it cost
(`usage_tap`): pi states no price on a gateway (OpenRouter), and its answers do. `tally(token)`
is the sum -- None when any 2xx answer carried no price, or a call was cut short or is still
open. A stream is whole at its `[DONE]`, counted before the CLI is handed it: Varic's relay
ends its answer only after its own bookkeeping, and pi hangs up at `[DONE]`. An error answer is
passed on and counts nothing. `PATHS` lets a host answer its own paths
(`agents_core.proxy`: the approvals gate and Varic's tools).
"""

import http.server
import json
import os
import secrets
import socketserver
import sys
import threading

import httpx

from .usage_tap import UsageTap

TOKENS = {}
TALLIES = {}
#: `<token>/<name>` a host answers itself: name -> fn(token, body) -> a JSON-able answer.
PATHS = {}
DROP = {'host', 'authorization', 'x-api-key', 'x-goog-api-key', 'content-length', 'connection', 'accept-encoding',
        'transfer-encoding'}  # fmt: skip
HOP = {'content-length', 'transfer-encoding', 'connection', 'content-encoding'}
_SERVER = {}
_lock = threading.Lock()


class _Tally:
    def __init__(self):
        self.total, self.open, self.unknown = 0.0, 0, False

    def start(self):
        with _lock:
            self.open += 1

    def end(self, cost):
        with _lock:
            self.open -= 1
            self.unknown = self.unknown or cost is None
            self.total += cost or 0.0


def register(upstream, headers, tally=False):
    token = secrets.token_urlsafe(32)
    TOKENS[token] = (upstream.rstrip('/'), headers)
    if tally:
        TALLIES[token] = _Tally()
    return token


def revoke(token):
    TOKENS.pop(token, None)
    TALLIES.pop(token, None)


def tally(token):
    """USD the token's calls cost, else None; the tally is forgotten."""
    t = TALLIES.pop(token, None)
    return None if t is None or t.unknown or t.open else t.total


def _join(upstream, rest) -> str:
    """The upstream URL of a request path. An upstream that ends in /v1 takes a path that starts
    with it too once: an Anthropic-API client adds /v1 itself."""
    if upstream.endswith('/v1') and rest.startswith('v1/'):
        rest = rest[3:]
    return f'{upstream}/{rest}'


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        """A CLI that drops its connection is not an error (Windows says so as a reset)."""
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


def port():
    with _lock:
        if 'server' not in _SERVER:
            server = _Server(('127.0.0.1', 0), _Handler)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            _SERVER['server'] = server
        return _SERVER['server'].server_address[1]


def unix_socket(directory):
    with _lock:
        if 'unix' not in _SERVER:
            os.makedirs(directory, mode=0o755, exist_ok=True)
            path = os.path.join(directory, 'proxy.sock')
            if os.path.exists(path):
                os.unlink(path)
            server = type(
                'Unix',
                (socketserver.ThreadingMixIn, socketserver.UnixStreamServer),
                {'daemon_threads': True},
            )(path, _Handler)  # Linux only: no AF_UNIX server on Windows
            os.chmod(path, 0o666)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            _SERVER['unix'] = server
        return _SERVER['unix'].server_address


def url(token, host, at=None):
    return f'http://{host}:{at or port()}/{token}'


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def _body(self):
        if self.headers.get('Transfer-Encoding', '').lower() == 'chunked':
            out = b''
            while size := int(self.rfile.readline().strip() or b'0', 16):
                out += self.rfile.read(size)
                self.rfile.readline()
            self.rfile.readline()
            return out
        return self.rfile.read(int(self.headers.get('Content-Length') or 0))

    def _forward(self):
        parts = self.path.split('/', 2)
        token, rest = (parts + ['', ''])[1:3]
        body = self._body()
        if rest in PATHS:
            answer = json.dumps(PATHS[rest](token, body)).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)
            return
        found = TOKENS.get(token)
        if not found:
            self.send_response(404)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        upstream, auth = found
        target = _join(upstream, rest)
        headers = {k: v for k, v in self.headers.items() if k.lower() not in DROP} | auth
        counted = TALLIES.get(token)
        if counted:
            counted.start()
        done = False
        try:
            with (
                httpx.Client(timeout=httpx.Timeout(600, connect=30)) as client,
                client.stream(self.command, target, headers=headers, content=body) as resp,
            ):
                self.send_response(resp.status_code)
                for k, v in resp.headers.items():
                    if k.lower() not in HOP:
                        self.send_header(k, v)
                self.send_header('Transfer-Encoding', 'chunked')
                self.end_headers()
                ok = 200 <= resp.status_code < 300
                tap = UsageTap(resp.headers.get('content-type', '')) if counted and ok else None
                for chunk in resp.iter_bytes():  # decoded, so content-encoding is not passed on
                    if tap and not done:
                        tap.feed(chunk)
                        if tap.whole:  # before the CLI has it: it may be gone the moment it does
                            counted.end(tap.cost())
                            done = True
                    self.wfile.write(b'%x\r\n%s\r\n' % (len(chunk), chunk))
                    self.wfile.flush()
                if counted and not done:  # before the last chunk, for the same reason
                    counted.end(tap.cost() if tap else 0.0)
                    done = True
                self.wfile.write(b'0\r\n\r\n')
        finally:
            if counted and not done:
                counted.end(None)

    do_GET = do_POST = _forward

    def log_message(self, *args):
        pass
