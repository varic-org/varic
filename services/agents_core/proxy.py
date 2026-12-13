import http.server
import json
import os
import secrets
import socketserver
import sys
import threading

import httpx

TOKENS = {}
DROP = {'host', 'authorization', 'x-api-key', 'x-goog-api-key', 'content-length', 'connection', 'accept-encoding',
        'transfer-encoding'}  # fmt: skip
HOP = {'content-length', 'transfer-encoding', 'connection', 'content-encoding'}
_SERVER = {}
_lock = threading.Lock()
on_gate = on_tools = read_input = None


def register(upstream, headers):
    token = secrets.token_urlsafe(32)
    TOKENS[token] = (upstream.rstrip('/'), headers)
    return token


def revoke(token):
    TOKENS.pop(token, None)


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
        if rest in ('__gate', '__tools'):
            asked = json.loads(body or b'{}')
            refused = ''
            if read_input and 'input' in asked:
                asked['input'], refused = read_input(asked.get('tool', ''), asked['input'])
            if refused:
                verdict = (
                    {'error': refused}
                    if rest == '__tools'
                    else {'decision': 'deny', 'reason': refused}
                )
            elif rest == '__tools':
                verdict = on_tools(token, asked) if on_tools else {'error': 'No tools here.'}
            else:
                verdict = (
                    on_gate(token, asked) if on_gate else {'decision': 'deny', 'reason': 'No gate.'}
                )
            answer = json.dumps(verdict).encode()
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
            for chunk in resp.iter_bytes():  # decoded, so content-encoding is not passed on
                self.wfile.write(b'%x\r\n%s\r\n' % (len(chunk), chunk))
                self.wfile.flush()
            self.wfile.write(b'0\r\n\r\n')

    do_GET = do_POST = _forward

    def log_message(self, *args):
        pass
