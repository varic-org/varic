"""Shared real-stack BROWSER harness.

Boots the backend's DESKTOP profile the way the desktop app does (`_desktop_stack.py`)
serving the BUILT web frontend same-origin, against a throwaway folder that is a real git
repository. Used by every `test_browser_*.py` here.

The seeded world is the shared workstreams one: pinned + unpinned General chats, an active
workstream with two chats, one that is behind its target, one that shipped.

THE PAGE IS THE DESKTOP PAGE. Every context is signed in with the install's session and
carries `window.varic` -- the surface `apps/desktop/preload.js` exposes under this backend,
name for name. A plain browser with no bridge is the hosted web app, which this stack is not.

NO MODEL RUNS: `claude` on the server's PATH is the desktop e2e's protocol stub. A chat turn
is a scripted answer, or the vendor's refusal when the message says `STUB-AUTHFAIL`.

Python for the SERVER: BACKEND_PY, else ./.venv, else this interpreter. The interpreter
running the tests needs playwright; the two need not be the same one.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # siblings, by bare name

import _desktop_stack as stack  # noqa: E402

REPO_ROOT = stack.REPO_ROOT
PYEXE = sys.executable
DIST = os.path.join(REPO_ROOT, 'apps', 'frontend', 'dist')
SEED_HELPERS = stack.SEED_HELPERS
orm = stack.orm
server_log = stack.server_log
shutdown_stack = stack.shutdown


def require_browser_deps():
    """Deps are a HARD gate: missing dist/playwright/backend python must go RED with a
    hint, never silently skip."""
    if not os.path.isfile(os.path.join(DIST, 'index.html')):
        raise AssertionError(
            'browser harness: apps/frontend/dist missing — build it: npm ci && npm run build -w apps/frontend'
        )
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except ImportError:
        raise AssertionError(
            f'browser harness: playwright missing in {PYEXE} — '
            f'pip install playwright && {PYEXE} -m playwright install chromium'
        )
    if stack.backend_python() is None:
        raise AssertionError(
            'browser harness: no python with django + gunicorn + cryptography + requests — '
            'pip install -r services/backend/requirements.txt (or set BACKEND_PY=...)'
        )


# `window.varic` under this backend: every name `apps/desktop/preload.js` leaves on the
# bridge once it has deleted the ones only the old local server answered, and none of
# those. Each answers what main answers when nothing is happening: no update staged, no
# folder picked, no runner started by this page. A method a journey needs to behave
# differently is overridden by that journey (`page.add_init_script` after this one).
VARIC_BRIDGE = """
(() => {
  const ok = async () => ({ ok: true })
  const nothing = async () => null
  const off = () => () => {}
  const snap = { orchestrator: { state: 'running', pid: 1, restarts: 0 }, runners: {} }
  window.varic = {
    backend: 'django',
    pickFolder: async () => ({ canceled: true }),
    pickProjectFolder: async () => ({ canceled: true }),
    initGitRepo: ok,
    addProject: async () => ({ ok: false, canceled: true }),
    setProjectToken: ok,
    generateSubscriptionToken: async () => ({ ok: false, error: 'not available in a test' }),
    cancelSubscriptionToken: ok,
    generateSubscriptionTokenPending: async () => ({ ok: false, error: 'not available in a test' }),
    cancelPendingToken: ok,
    openExternal: ok,
    getConfig: async () => ({ debug: false }),
    appVersion: async () => '0.0.0-e2e',
    start: ok, stop: ok, restart: ok,
    status: async () => snap,
    recentLogs: async () => [],
    setDebug: ok,
    revealLogFile: ok,
    getLogBundle: async () => ({ ok: false, error: 'not available in a test' }),
    runnerControl: async () => ({ ok: true, snapshot: snap }),
    onLog: off, onStatus: off,
    getShellUpdate: nothing, onShellUpdate: () => {}, openDownloadPage: async () => {},
    getUiUpdate: nothing, onUiUpdate: off,
    projectDeleted: ok,
    openCloudWindow: ok,
    teamWorkspaces: async () => ({ origin: null, host: '', state: 'none', ever: false, email: '', workspaces: [] }),
    onCloudChanged: off,
  }
})()
"""


def new_context(browser, state, **kw):
    """A browser context that is the desktop app's window on `state`'s stack: signed in
    with the install's session, the preload bridge present, and a user who has already
    seen the setup checklist.

    The checklist opens by itself on a project's first visit and sits over the page, and
    every fresh context is a first visit. These journeys are about the page under it."""
    web = stack.session(state)
    ctx = browser.new_context(**kw)
    ctx.add_cookies([{'name': c.name, 'value': c.value, 'url': web.origin} for c in web.jar])
    ctx.add_init_script(VARIC_BRIDGE)
    ctx.add_init_script(
        '(() => { const get = Storage.prototype.getItem;'
        ' Storage.prototype.getItem = function (k) {'
        " return String(k).startsWith('varic.checklist.opened.') ? '1' : get.call(this, k) } })()"
    )
    return ctx


def _call(port, method, path, body=None):
    return stack._SESSIONS[port].call(method, path, body)


def api_get(port, path):
    return _call(port, 'GET', path)


def api_post(port, path, body=None):
    return _call(port, 'POST', path, body)


def api_put(port, path, body=None):
    return _call(port, 'PUT', path, body)


def api_patch(port, path, body=None):
    return _call(port, 'PATCH', path, body)


def api_delete(port, path):
    return _call(port, 'DELETE', path)


def boot_stack(pin_stream_conv=False) -> dict:
    """Boot the whole stack; returns a state dict (tmp/pid/port/proc + seeded ids).

    pin_stream_conv: pin the workstream's first chat at seed time (the R23 gate needs it
    UNPINNED so it can exercise the pin flow itself)."""
    state = stack.boot(name='Browser E2E', frontend_dist=DIST)
    try:
        _seed(state, pin_stream_conv)
    except BaseException:
        stack.shutdown(state)
        raise
    return state


def _seed(state, pin_stream_conv):
    web, pid = stack.session(state), state['pid']

    # Workstreams through the API; the rows no route writes, through the models.
    def mk_stream(name):
        return web.call('POST', f'/api/devtools/streams/?project_id={pid}', {'name': name})['id']

    state['sid_a'] = mk_stream('Checkout flow')  # active, two chats: the card-click journey
    state['sid_b'] = mk_stream('Payments')  # active, BEHIND its target: the behind badge
    state['sid_c'] = mk_stream('Login revamp')  # SHIPPED: shipped badge + read-only room
    state.update(
        orm(
            state,
            SEED_HELPERS
            + f"""
import time
u, a = 'user', 'assistant'
out = {{}}
# General: one pinned + one unpinned (order of insert = latest_activity order).
out['conv_g1'] = mk_conv('Pinned plan', None, [(u, 'Plan the pinned work'), (a, 'Pinned plan reply')], pinned=True)[0]
out['conv_g2'] = mk_conv('Older idea', None, [(u, 'An older idea to explore'), (a, 'Older idea reply')])[0]
out['conv_a1'] = mk_conv('Checkout kickoff', {state['sid_a']}, [(u, 'First checkout thought'), (a, 'Checkout reply one')], pinned={bool(pin_stream_conv)!r})[0]
# 'Checkout latest' must be UNAMBIGUOUSLY the most recent: two chats seeded in the same
# instant tie on latest_activity and the card's continue-target becomes list-order luck.
time.sleep(1.1)
out['conv_a2'] = mk_conv('Checkout latest', {state['sid_a']}, [(u, 'Latest checkout message'), (a, 'Checkout reply two')])[0]
mk_conv('Payments chat', {state['sid_b']}, [(u, 'Payments kickoff'), (a, 'Payments reply')])
RunSession.objects.filter(pk={state['sid_b']}).update(behind_count=2)
mk_conv('Login chat', {state['sid_c']}, [(u, 'Login revamp history'), (a, 'Login reply')])
RunSession.objects.filter(pk={state['sid_c']}).update(
    status='closed', merge_state='shipped', closed_at=timezone.now())
""",
        )
    )
