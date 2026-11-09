"""One render over the socket, from OUTSIDE the server: HTML on stdin, one line on stdout.

`python -m renderer.probe < page.html` prints `<status> <first four bytes> <seconds>` and
exits 0 on a PDF, 1 on anything else. It is what `infra/scripts/renderer_container_check.sh`
runs in a second container that has the socket volume mounted read-only — the same position
the API is in — so the answer it prints is the one a chat turn would get.
"""

import http.client
import sys
import time

from .health import UnixHTTPConnection
from .server import SOCKET

#: Over the server's own worst case (a slot wait plus its wall), as the API's client is.
READ_TIMEOUT_S = 60


def main(path: str = SOCKET) -> int:
    html = sys.stdin.buffer.read()
    conn = UnixHTTPConnection(path, timeout=READ_TIMEOUT_S)
    started = time.monotonic()
    try:
        conn.request('POST', '/render/pdf', body=html, headers={'Content-Length': str(len(html))})
        resp = conn.getresponse()
        head = resp.read()[:4]
    except (OSError, http.client.HTTPException) as exc:
        print(f'unreachable {type(exc).__name__} {time.monotonic() - started:.1f}')
        return 1
    finally:
        conn.close()
    print(f'{resp.status} {head!r} {time.monotonic() - started:.1f}')
    return 0 if resp.status == 200 and head == b'%PDF' else 1


if __name__ == '__main__':
    sys.exit(main())
