"""The render sidecar's server: HTML in, PDF out, over a unix socket and nothing else.

WHY THIS IS A SERVICE. A cloud chat turn renders its PDF inside the gunicorn web worker's
streaming response. That image has no browser and must never grow one, and the cage needs
podman and a non-root user, which it has neither of. So Chromium lives HERE, in a container
whose compose stanza is the boundary: `network_mode: none`, read-only rootfs, every
capability dropped, non-root, no environment, no secret, nothing of a customer's mounted.
The API reaches it through one socket on a shared tmpfs volume
(`devtools.browser_renderer.RendererBrowser`); there is no port to publish and no network
for the page to use.

THE PAGE IS WRITTEN BY A MODEL, so every render gets a process of its own
(`render_in_child`): a fresh `python -m renderer.worker`, a fresh Chromium, a private HOME
that is deleted afterwards, and a hard wall after which its whole process tree is killed.
Nothing one document did is there when the next one arrives.

THE WIRE (HTTP/1.1, one request per connection):

    GET  /healthz     200 {"ok": true, "busy": n, "max": 2}; 503 until a real render of
                      `<p>ok</p>` has passed in this container
    POST /render/pdf  body = the HTML, Content-Length required -> 200 application/pdf

Every refusal is JSON `{"error": code, "detail": sentence}` — the codes are `_STATUS`
below. `detail` is one line, at most 200 characters, with filesystem paths removed, because
it is read by a person in a chat answer. A PDF over the chat cap but under `PDF_CAP` is
returned as it is: `llm_core.outputs.Outputs._render` owns the sentence about the cap.

Stdlib only. Playwright is imported by the worker, never here.

Tests: `renderer/tests/test_server.py`.
Run from services/:
    PYTHONPATH=. python3 -m unittest renderer.tests.test_server -v
"""

import contextlib
import json
import os
import re
import shutil
import signal
import socketserver
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler

from llm_core.outputs import MAX_BYTES, MAX_MB

#: On the `renderer_sock` volume; the API mounts the same volume read-only.
SOCKET = '/run/renderer/render.sock'

#: Chromiums at once. Each is ~300 MB at peak against the container's 1536 MB.
MAX_CONCURRENT = 2

#: How long a request waits for one of those before it is told `busy`.
SLOT_WAIT_S = 10

#: One render's whole life. Over `llm_core.browser.RENDER_TIMEOUT_MS`, which stops the page;
#: this stops the process whether or not the page was stopped.
WALL_S = 45

#: Past this a PDF is not carried at all. Between `MAX_BYTES` and here it is, so the caller
#: can refuse it in its own words with the real size.
PDF_CAP = 4 * MAX_BYTES

WORKER_ARGV = (sys.executable, '-m', 'renderer.worker')
SELF_TEST_HTML = b'<p>ok</p>'

_STATUS = {
    'empty': 400,
    'not_found': 404,
    'method_not_allowed': 405,
    'length_required': 411,
    'too_large': 413,
    'render_failed': 422,
    'busy': 429,
    'pdf_too_large': 500,
    'timeout': 504,
}
_ROUTES = {'/healthz': 'GET', '/render/pdf': 'POST'}

#: An unread request body this size or smaller is read and dropped before the answer, so
#: the client reads the refusal instead of a reset. Anything larger is just hung up on.
_DRAIN_CAP = 2 * MAX_BYTES

_PATH = re.compile(r'(?<![\w:/.])(?:/[\w.@+-]+)+/?')


class RenderError(Exception):
    """A refusal with its wire code. `detail` is cleaned on the way out, not here."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def _clean(text: str) -> str:
    """One line, no filesystem path, 200 characters."""
    lines = [line.strip() for line in str(text).splitlines() if line.strip()]
    return _PATH.sub('<path>', lines[0] if lines else 'no reason given')[:200]


def _kill_group(pgid: int) -> None:
    with contextlib.suppress(OSError):
        os.killpg(pgid, signal.SIGKILL)


def _kill_tree(proc) -> None:
    """Kill the worker's process group AND every group under it, while the worker still
    lives to anchor the tree.

    The worker leads its own session, so its pid is its group — but Playwright starts
    Chromium in a process group of ITS own (measured: the browser's pgid is its own pid), so
    `killpg` on the worker does not reach it and a spinning page could outlive the wall
    under init. A descendant cannot be in this server's group (it was born in another
    session), so no group found here is ours.
    """
    under, groups = {proc.pid}, {proc.pid}
    try:
        table = subprocess.run(
            ['ps', '-A', '-o', 'pid=,ppid=,pgid='],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        ).stdout
        rows = [[int(n) for n in line.split()] for line in table.splitlines() if line.strip()]
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        # Loud, because the quiet version of this is a Chromium nobody is killing.
        print(f'ps failed ({exc}): killing the worker group only', file=sys.stderr)
        rows = []
    grew = True
    while grew:  # ps does not list parents before children
        grew = False
        for pid, ppid, pgid in rows:
            if ppid in under and pid not in under:
                under.add(pid)
                groups.add(pgid)
                grew = True
    for pgid in groups - {os.getpgrp()}:
        _kill_group(pgid)


def render_in_child(html: bytes, *, argv=WORKER_ARGV, wall_s=WALL_S, tmp: str = '/tmp') -> bytes:
    """Render one page in a process that exists only for it.

    HOME and TMPDIR are one private directory, so the Chromium profile and anything else the
    browser writes die with it — including when the wall kills the tree mid-render, which is
    the case that would otherwise fill the sized `/tmp` one leaked profile at a time.
    """
    home = os.path.join(tmp, f'r-{uuid.uuid4().hex}')
    os.mkdir(home, 0o700)
    proc = None
    try:
        proc = subprocess.Popen(
            list(argv),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            env={**os.environ, 'HOME': home, 'TMPDIR': home},
        )
        try:
            out, err = proc.communicate(html, timeout=wall_s)
        except subprocess.TimeoutExpired:
            _kill_tree(proc)
            # Bounded: a survivor holding the pipes must not turn the wall into a hang.
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.communicate(timeout=5)
            raise RenderError('timeout', f'the render exceeded its {wall_s:g}s wall') from None
        if proc.returncode != 0:
            words = err.decode('utf-8', 'replace').strip().splitlines()
            raise RenderError(
                'render_failed', words[-1] if words else f'the renderer exited {proc.returncode}'
            )
        return out
    finally:
        if proc is not None:
            _kill_group(proc.pid)  # whatever of the worker's own group outlived it
        shutil.rmtree(home, ignore_errors=True)


class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True
    request_queue_size = 32

    def __init__(
        self, path, render=render_in_child, max_concurrent=MAX_CONCURRENT, slot_wait_s=SLOT_WAIT_S
    ):
        with contextlib.suppress(FileNotFoundError):
            os.unlink(path)  # a socket left by the container's previous life
        super().__init__(path, Handler)
        # The API runs as another uid in another container; the volume is the access control.
        os.chmod(path, 0o666)
        self._render = render
        self.max = max_concurrent
        self.slot_wait_s = slot_wait_s
        self._slots = threading.BoundedSemaphore(max_concurrent)
        self._lock = threading.Lock()
        self.busy = 0
        self.ready = False

    def self_test(self) -> bool:
        """One real render. Health is 503 until this has passed, so a container whose Chromium
        cannot start is never reported healthy on the strength of an open socket."""
        try:
            self.ready = self._render(SELF_TEST_HTML)[:4] == b'%PDF'
        except Exception as exc:  # noqa: BLE001 — the reason is logged; the answer is "not ready"
            self.ready = False
            print(f'self-test failed: {_clean(getattr(exc, "detail", exc))}', file=sys.stderr)
        return self.ready

    def render(self, html: bytes) -> bytes:
        if not self._slots.acquire(timeout=self.slot_wait_s):
            raise RenderError(
                'busy', f'all {self.max} render slots stayed busy for {self.slot_wait_s:g}s'
            )
        with self._lock:
            self.busy += 1
        try:
            pdf = self._render(html)
        except RenderError:
            raise
        except Exception as exc:  # noqa: BLE001 — a spawn failure is an answer, not a hang-up
            raise RenderError('render_failed', str(exc) or type(exc).__name__) from exc
        finally:
            with self._lock:
                self.busy -= 1
            self._slots.release()
        if len(pdf) > PDF_CAP:
            raise RenderError(
                'pdf_too_large', f'the page rendered to more than {PDF_CAP // (1024 * 1024)} MB'
            )
        return pdf


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'varic-renderer'
    sys_version = ''
    timeout = 30  # a client that stops sending does not hold a thread

    def address_string(self):
        # A unix peer has no address: `client_address` is '' and the stock logger indexes it.
        return 'unix'

    def log_request(self, code='-', size='-'):
        # A request line that never parsed leaves no `path`; the stock 400 still has to go out.
        if getattr(self, 'path', None) != '/healthz' or code != 200:
            super().log_request(code, size)

    def _dispatch(self):
        self.close_connection = True
        began = time.monotonic()
        length = self.headers.get('Content-Length')
        # ASCII digits only, and few of them: `isdigit` alone admits '²' and a 5000-digit
        # number, and either one is an exception out of `int` instead of a refusal.
        plain = bool(length) and length.isascii() and length.isdigit() and len(length) < 12
        self._unread = int(length) if plain else None
        try:
            status, ctype, body = self._answer()
        except RenderError as exc:
            status, ctype = _STATUS[exc.code], 'application/json'
            body = json.dumps({'error': exc.code, 'detail': _clean(exc.detail)}).encode()
            self.log_message(
                '%s after %.1fs: %s', exc.code, time.monotonic() - began, body.decode()
            )
        self._drain()
        self.send_response(status)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Connection', 'close')
        # A client that gave up (its own read timeout) is not this server's traceback.
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            self.end_headers()
            self.wfile.write(body)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _dispatch

    def _answer(self):
        want = _ROUTES.get(self.path)
        if want is None:
            raise RenderError('not_found', 'no such path')
        if self.command != want:
            raise RenderError('method_not_allowed', f'this path takes {want}')
        if want == 'GET':
            srv = self.server
            health = {'ok': srv.ready, 'busy': srv.busy, 'max': srv.max}
            return (200 if srv.ready else 503), 'application/json', json.dumps(health).encode()
        if self._unread is None:
            raise RenderError('length_required', 'a render needs a Content-Length')
        if self._unread == 0:
            raise RenderError('empty', 'there was no HTML to render')
        if self._unread > MAX_BYTES:
            raise RenderError(
                'too_large', f'the page is larger than the {MAX_MB} MB a render takes'
            )
        html = self.rfile.read(self._unread)
        declared, self._unread = self._unread, 0
        if len(html) != declared:
            raise RenderError('empty', 'the page stopped arriving before its declared length')
        return 200, 'application/pdf', self.server.render(html)

    def _drain(self):
        left = self._unread or 0
        if left > _DRAIN_CAP:
            return
        while left > 0:
            chunk = self.rfile.read(min(left, 65536))
            if not chunk:
                return
            left -= len(chunk)


def main() -> int:
    srv = Server(SOCKET)

    def boot():
        # Backs off: each failed try is a Chromium launch, and a sidecar that cannot start
        # one must not spend its CPU allowance retrying every few seconds for ever.
        pause = 5
        while not srv.self_test():
            time.sleep(pause)
            pause = min(pause * 2, 300)
        print('ready', file=sys.stderr)

    threading.Thread(target=boot, daemon=True).start()
    srv.serve_forever()
    return 0


if __name__ == '__main__':
    sys.exit(main())
