from __future__ import annotations

import http.server
import json
import os
import re
import socket
import threading

from agents_core.triggers import MAX_BODY

PORT = int(os.environ.get('VARIC_AGENTS_HOOK_PORT', '8787'))
_PATH = re.compile(r'^/api/agents/hooks/(\d+)/([^/?]+)/?(\?.*)?$')
_SERVER = {}


class _Server(http.server.ThreadingHTTPServer):
    """Binds exclusively: Windows' SO_REUSEADDR would let a second app share the port and get
    half the calls, so a taken port must fail and move on to the next one."""

    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class _Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        from django.db import close_old_connections

        from . import agents_triggers

        found = _PATH.match(self.path)
        size = int(self.headers.get('Content-Length') or 0)
        if not found:
            return self._send(404, {'error': 'Not found.'})
        if size > MAX_BODY:
            return self._send(413, {'error': 'That body is too large.'})
        body = self.rfile.read(size).decode('utf-8', 'replace')
        close_old_connections()
        try:
            status, answer = agents_triggers.receive(int(found[1]), found[2], body,
                                                     wait='wait=1' in (found[3] or ''),
                                                     delivery=agents_triggers.delivery(self.headers),
                                                     event=self.headers.get(agents_triggers.EVENT_HEADER) or '')  # fmt: skip
        finally:
            close_old_connections()
        self._send(status, answer)

    def _send(self, status, answer):
        data = json.dumps(answer).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def start() -> int:
    """Bind the listener (the preferred port, or the next free one); returns its port."""
    if 'server' not in _SERVER:
        for port in range(PORT, PORT + 20):
            try:
                server = _Server(('127.0.0.1', port), _Handler)
                break
            except OSError:
                continue
        else:
            raise RuntimeError('No free port for webhook triggers.')
        threading.Thread(target=server.serve_forever, name='varic-agent-hooks', daemon=True).start()
        _SERVER['server'] = server
    return _SERVER['server'].server_address[1]


def base_url() -> str:
    return f'http://127.0.0.1:{start()}'
