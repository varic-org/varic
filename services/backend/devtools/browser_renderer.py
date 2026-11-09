"""The cloud plane's browser where there is no podman: the render sidecar.

`llm_core.browser` is the seam; this is the backend the API and the worker register into
it (`devtools.apps.DevtoolsConfig.ready`) when compose has given them a socket. A chat
turn renders inside the gunicorn web worker's streaming response, in an image with no
browser, as root and without podman — so `CageBrowser` is never available there, and
before this backend every cloud PDF fell back to an HTML file.

THE BOUNDARY IS THE SIDECAR'S CONTAINER, not this file: no network at all, read-only
rootfs, every capability dropped, non-root, no secret in its environment, a fresh process
and a fresh Chromium per page (`services/renderer/server.py`, and the `renderer` stanza in
both compose files). All this file holds is a client for one unix socket on a tmpfs volume
it has mounted read-only. There is no host, no port and no credential to get wrong.

ABSENT, NEVER A STUB. `VARIC_RENDERER_SOCKET` unset means this is not registered at all
(the desktop plane, a test run, a deployment without the sidecar), and a socket that is not
there means `available()` is False, so the seam says which browser was missing instead of
this one raising.

Tests: `devtools/tests/test_browser_renderer.py` (the real server, a fake Chromium).
"""

import http.client
import json
import os
import socket
import stat

from django.conf import settings

from llm_core import browser as seam
from llm_core import outputs

#: The sidecar is on the same box; a connect that has not happened by now will not.
CONNECT_TIMEOUT_S = 2

#: Over the sidecar's own worst case — 10s waiting for a slot plus its 45s wall — so the
#: reason a render failed is the sidecar's sentence and not this client's timeout.
READ_TIMEOUT_S = 60

#: The most this will read. The sidecar refuses a PDF over 4x the chat cap itself; the +1
#: is what lets a body that ignored that be seen as too long rather than silently clipped.
READ_CAP = 4 * outputs.MAX_BYTES + 1


class _UnixConnection(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__('localhost', timeout=READ_TIMEOUT_S)
        self._path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(CONNECT_TIMEOUT_S)
        self.sock.connect(self._path)
        self.sock.settimeout(self.timeout)


class RendererBrowser:
    name = 'renderer'
    isolated = True

    def __init__(self, socket_path: str):
        self.socket_path = socket_path

    def available(self) -> bool:
        """The socket exists. Asked on every call, never cached: the sidecar restarts on its
        own schedule, and a remembered answer would outlive the thing it described."""
        try:
            return stat.S_ISSOCK(os.stat(self.socket_path).st_mode)
        except OSError:
            return False

    def render_pdf(self, html: str) -> bytes:
        conn = _UnixConnection(self.socket_path)
        try:
            conn.request(
                'POST',
                '/render/pdf',
                body=html.encode('utf-8'),
                headers={'Content-Type': 'text/html; charset=utf-8'},
            )
            resp = conn.getresponse()
            declared = resp.getheader('Content-Length') or ''
            body = resp.read(READ_CAP)
        finally:
            conn.close()
        if resp.status != 200:
            raise RuntimeError(_detail(resp.status, body))
        # `read(n)` returns what arrived and never says it was short: a sidecar killed or
        # recreated mid-answer would otherwise leave the first bytes of a PDF stored as one.
        if len(body) >= READ_CAP:
            raise RuntimeError('the render sidecar sent more than a PDF may be')
        if not declared.isdigit() or int(declared) != len(body):
            raise RuntimeError('the render sidecar hung up before the whole PDF arrived')
        return body


def _detail(status: int, body: bytes) -> str:
    """The sidecar's own sentence, or the status when what answered was not the sidecar."""
    try:
        return json.loads(body)['detail']
    except (ValueError, KeyError, TypeError):
        return f'the render sidecar answered {status}'


def register() -> None:
    """Offer this backend to the seam where compose mounted a sidecar socket. Called from
    Django's app-ready AFTER the cage's, so a box that does have a rootless podman keeps
    using it; re-registering the name replaces it, so a double ready() cannot queue two."""
    if settings.VARIC_RENDERER_SOCKET:
        seam.register(RendererBrowser(settings.VARIC_RENDERER_SOCKET))
