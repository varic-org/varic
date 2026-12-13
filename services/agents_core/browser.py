"""Install the optional browser image and call its turn-local stdio tool."""

import base64
import hashlib
import queue
import subprocess
import threading
import uuid
from pathlib import Path

from llm_core.tools.browser import NAME

from . import sandbox
from .proc import Proc

_SCRIPT = Path(__file__).with_name('browser.cjs')
_RECIPE = b"""ENV PLAYWRIGHT_BROWSERS_PATH=/opt/varic-browser/browsers
RUN npm install --prefix /opt/varic-browser --omit=dev playwright@1.65.2 \\
 && /opt/varic-browser/node_modules/.bin/playwright install --with-deps chromium \\
 && rm -rf /var/lib/apt/lists/* && npm cache clean --force
"""
_LOCK = threading.Lock()


def image_tag():
    digest = hashlib.sha256(sandbox.tag().encode() + _RECIPE + _SCRIPT.read_bytes())
    return f'varic-agent-browser:{digest.hexdigest()[:12]}'


def ready(runtime):
    try:
        return (
            sandbox._run(
                [runtime.bin, 'image', 'inspect', image_tag()], capture_output=True, timeout=15
            ).returncode
            == 0
        )
    except (OSError, subprocess.SubprocessError):
        return False


def install(runtime):
    if runtime is None:
        raise RuntimeError('Start Docker or Podman on the agent worker to install the browser.')
    with _LOCK:
        if ready(runtime):
            return
        base = sandbox.image(runtime)
        encoded = base64.b64encode(_SCRIPT.read_bytes())
        recipe = f'FROM {base}\n'.encode() + _RECIPE
        recipe += b'RUN echo ' + encoded + b' | base64 -d > /opt/varic-browser/browser.cjs\n'
        sandbox._build(runtime, image_tag(), lambda _: None, recipe=recipe)


class TurnBrowser:
    def __init__(self, box, home, cwd):
        self.box, self.cwd = box, cwd
        self.artifacts = f'browser-{uuid.uuid4().hex}'
        Path(home, self.artifacts).mkdir(mode=0o700)
        self.lock = threading.Lock()
        self.proc = None
        self.closed = False

    def call(self, name, inputs, fallback):
        if name != NAME:
            if fallback is None:
                raise ValueError('Unknown tool.')
            return fallback(name, inputs)
        with self.lock:
            if self.closed:
                raise RuntimeError('This turn has ended.')
            if self.proc is None:
                self.proc = Proc(
                    [self.box.rt.bin, 'exec', '-i', self.box.name, 'node',
                     '/opt/varic-browser/browser.cjs', f'{sandbox.HOME}/{self.artifacts}'],
                    None,
                    self.cwd,
                )  # fmt: skip
            self.proc.send({'input': inputs})
            try:
                reply = self.proc.events.get(timeout=30)
            except queue.Empty:
                self.closed = True
                raise RuntimeError('The browser stopped responding.') from None
            if reply is None:
                self.closed = True
                raise RuntimeError(self.proc.last_error() or 'The browser process ended.')
            if 'error' in reply:
                raise ValueError(reply['error'])
            return reply['text']

    def close(self):
        self.closed = True
        if self.proc:
            self.proc.close({'close': True})
