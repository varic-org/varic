"""Varic's boot for e2e-engine (packages/e2e-engine): the desktop profile's backend serving a fresh UI build, signed in,
with one local project, the journeys' seed world and the box helper that runs agent turns.

    python e2e/boot.py          # prints READY <origin> <state.json>, then holds the app

The same instance /verify drives (`.claude/skills/verify/verify.py up`), in its own temp folder
so the two never meet. `claude` is the repo's stub: no model runs and nothing leaves the machine
unless a test points a provider at E2E_MODEL_URL (the lane's model, fake or real).
E2E_DIST reuses a built UI instead of building one (a CI step builds once).

On the real lane (E2E_LANE=real) the project's AI is the lane's model instead: Test server on
E2E_MODEL_URL, the save that stands on it, and a harness running every role on that model,
exactly as the "My model" dialog does. The server may then reach that one host, nothing else.
"""

import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, 'infra', 'scripts', 'journeys'))
sys.path.insert(0, os.path.join(REPO, '.claude', 'skills', 'verify'))

import _browser_harness as harness  # noqa: E402
import _desktop_stack as stack  # noqa: E402
from verify import STUB, build_ui, start_box  # noqa: E402


def connect_model(state) -> str:
    """The project's AI becomes the lane's model; returns the model Test server settled on."""
    web, pid = stack.session(state), state['pid']
    server = {
        'base_url': os.environ['E2E_MODEL_URL'],
        'token': os.environ.get('E2E_MODEL_KEY', ''),
        'model': os.environ.get('E2E_MODEL_NAME', ''),
    }
    run = web.call('POST', f'/api/devtools/projects/{pid}/endpoint/checks/', server)['run_id']
    view, after, deadline = {'state': 'queued'}, 0, time.monotonic() + 600
    while view['state'] in ('queued', 'running') and time.monotonic() < deadline:
        time.sleep(3)
        view = web.call('GET', f'/api/devtools/endpoint/checks/{run}/?after={after}')
        after = view.get('seq', after)
        print(f'boot: Test server {view["state"]} ({after} steps)', file=sys.stderr, flush=True)
    tested = view.get('tested_model')
    if view['state'] != 'done' or not tested:
        sys.exit(
            f'boot: Test server on the lane model ended {view["state"]} ({tested or "no model"})'
        )
    web.call('PUT', f'/api/devtools/projects/{pid}/endpoint/', {**server, 'check_run_id': run})
    model = f'endpoint/{tested}'
    harness_id = web.call(
        'POST',
        '/api/devtools/harnesses/',
        {'name': f'E2E · {tested}', 'description': 'Every role on the lane model.', 'worker_model': model,
         'review_model': model, 'worker_effort': '', 'review_effort': ''},
    )['id']  # fmt: skip
    web.call('PATCH', f'/api/devtools/projects/{pid}/', {'harness_id': harness_id})
    return tested


def main() -> None:
    out = os.environ.get('E2E_OUT') or tempfile.mkdtemp(prefix='varic-e2e-')
    os.makedirs(out, exist_ok=True)
    dist = os.environ.get('E2E_DIST')
    if not dist:
        dist = os.path.join(out, 'dist')
        build_ui(dist)
    real = os.environ.get('E2E_LANE') == 'real'
    host = urllib.parse.urlsplit(os.environ.get('E2E_MODEL_URL', '')).hostname or ''
    # The real lane lets the lane model's host through; every other vendor still dials nothing.
    extra = {'HTTPS_PROXY': '', 'NO_PROXY': f'127.0.0.1,localhost,{host}'} if real else {}
    if os.environ.get(
        'PLAYWRIGHT_BROWSERS_PATH'
    ):  # chat's PDFs render in a Chromium, as the app's do
        extra['PLAYWRIGHT_BROWSERS_PATH'] = os.environ['PLAYWRIGHT_BROWSERS_PATH']
    state = stack.boot(name='E2E', frontend_dist=dist, fallback=STUB, extra_env=extra)
    box = None
    try:
        harness._seed(state, pin_stream_conv=False)
        model = connect_model(state) if real else ''
        box = start_box(state)
        threading.Thread(target=box.wait, daemon=True).start()
        web = stack.session(state)
        path = os.path.join(out, 'app_state.json')
        with open(path, 'w') as f:
            json.dump(
                {
                    'origin': state['origin'],
                    'project_id': state['pid'],
                    'seeded': {k: v for k, v in state.items() if k.startswith(('sid_', 'conv_'))},
                    'cookies': {c.name: c.value for c in web.jar},
                    'stub_dir': state['stub_dir'],
                    'server_log': os.path.join(state['tmp'], 'server.log'),
                    'model': model,
                },
                f,
                indent=1,
            )
        print(f'READY {state["origin"]} {path}', flush=True)
        state['proc'].wait()
    finally:
        if box and box.poll() is None:
            box.terminate()
        stack.shutdown(state)


def _tether():
    """The engine holds our stdin open and never writes it: EOF means the engine is gone (even
    SIGKILLed), so shut down the way SIGTERM does."""
    while sys.stdin.buffer.read(65536):
        pass
    os.kill(os.getpid(), signal.SIGTERM)


if __name__ == '__main__':
    # The engine ends a run with SIGTERM to this group: shut the stack down, not just die.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    threading.Thread(target=_tether, daemon=True).start()
    try:
        main()
    except KeyboardInterrupt:
        pass
    except subprocess.CalledProcessError as e:
        sys.exit(f'boot failed: {e}')
