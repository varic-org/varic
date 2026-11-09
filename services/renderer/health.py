"""The container's healthcheck: GET /healthz over the socket, exit 0 or 1.

`python -m renderer.health` is the compose `healthcheck.test` — the image has no curl, and
a unix socket is not something curl-less tooling can probe. `UnixHTTPConnection` is also
what the tests drive the server with.
"""

import http.client
import socket
import sys

from .server import SOCKET


class UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, path, timeout=3):
        super().__init__('localhost', timeout=timeout)
        self._path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self._path)


def main(path: str = SOCKET) -> int:
    conn = UnixHTTPConnection(path)
    try:
        conn.request('GET', '/healthz')
        resp = conn.getresponse()
        resp.read()  # hanging up mid-answer would be the server's broken pipe, every 30s
        return 0 if resp.status == 200 else 1
    except (OSError, http.client.HTTPException):
        return 1
    finally:
        conn.close()


if __name__ == '__main__':
    sys.exit(main())
