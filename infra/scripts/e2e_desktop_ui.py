"""The part of `e2e_desktop_backend.py` that is the desktop app's own view of the server:
the interface it loads, and the question it asks to start its runners.

Not run on its own: `e2e_desktop_backend.py` boots the server and calls these.
"""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

import e2e_kit as base


def fetch(origin, path, headers=None):
    """(status, content type, body) of a GET outside the API prefix."""
    req = urllib.request.Request(origin + path, headers=headers or {})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            req, timeout=20
        ) as resp:
            return resp.status, resp.headers.get('Content-Type', ''), resp.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers.get('Content-Type', ''), exc.read().decode('utf-8', 'replace')


def interface_is_served(origin, dist):
    """A stand-in dist (this journey needs no frontend build): what matters is what the
    server does with one."""
    os.makedirs(os.path.join(dist, 'assets'))
    with open(os.path.join(dist, 'index.html'), 'w') as f:
        f.write(
            '<html><head></head><body><div id="root"></div>'
            '<script type="module" src="/assets/app-e2e.js"></script></body></html>'
        )
    with open(os.path.join(dist, 'assets', 'app-e2e.js'), 'w') as f:
        f.write('/* e2e */')
    s, _, html = fetch(origin, '/')
    base.check(
        'GET / -> the interface, with __VARIC_API_BASE__ and __VARIC_UI_VERSION__ ahead of it',
        s == 200
        and "window.__VARIC_API_BASE__='';" in html
        and "window.__VARIC_UI_VERSION__='';" in html
        and html.index('__VARIC_API_BASE__') < html.index('<script type="module"'),
        f'{s} {html[:200]}',
    )
    s, _, js = fetch(origin, '/assets/app-e2e.js')
    base.check('GET /assets/<file> -> 200', (s, js) == (200, '/* e2e */'), f'{s}')
    s, ctype, raw = fetch(origin, '/api/nope')
    base.check(
        'GET /api/nope -> JSON 404, not the interface',
        s == 404 and ctype.startswith('application/json') and 'detail' in json.loads(raw),
        f'{s} {ctype}',
    )


def runner_token(origin, host_token, pid) -> str:
    """The project's runner token, as the app is given it."""
    s, _, raw = fetch(
        origin, '/api/devtools/host/local-projects/', {'X-Varic-Host-Token': host_token}
    )
    rows = json.loads(raw) if s == 200 else []
    return next((r['runner_token'] for r in rows if r['id'] == pid), '')


def app_is_told_what_runs_here(origin, host_token, pid, repo, runner_token):
    s, _, raw = fetch(origin, '/api/devtools/host/local-projects/')
    base.check('GET /host/local-projects/ without the app token -> 403', s == 403, f'{s}')
    s, _, raw = fetch(
        origin, '/api/devtools/host/local-projects/', {'X-Varic-Host-Token': host_token}
    )
    rows = json.loads(raw) if s == 200 else []
    base.check(
        'GET /host/local-projects/ -> the project, its folder and its runner token',
        rows == [{'id': pid, 'repo_path': repo, 'runner_token': runner_token}],
        f'{s} {[{**r, "runner_token": "…"} for r in rows]}',
    )


def a_master_folder_is_recorded_as_master(api, new_api, folder, git_env, host_token):
    """R1: a folder whose default branch is not `main` is recorded as what it is, and the
    runner is told the same."""
    os.makedirs(folder)
    for args in (
        ('init', '-q', '-b', 'master'),
        ('-c', 'user.name=e2e', '-c', 'user.email=e2e@test.com', 'commit', '-q')
        + ('--allow-empty', '-m', 'init'),
    ):
        subprocess.run(['git', *args], cwd=folder, env=git_env, check=True, capture_output=True)
    body = {
        'name': 'e2e-master',
        'repo_path': folder,
        'harness_id': 'claude',
        'model_access': 'subscription',
    }
    s, proj = api.call('POST', '/projects/', body)
    recorded = proj.get('default_branch') if s == 200 and isinstance(proj, dict) else None
    base.check(
        'POST /projects/ on a `master` folder -> default_branch master',
        recorded == 'master',
        f'{s} {proj}',
    )
    if s != 200:
        return
    api.call(
        'PUT',
        f'/projects/{proj["id"]}/credentials/',
        {'claude_oauth_token': 'sk-ant-oat01-e2e-FAKE'},
    )
    s, creds = new_api.call(
        'GET',
        '/runner/credentials/',
        bearer=runner_token(new_api.origin, host_token, proj['id']),
    )
    base.check(
        'runner/credentials/ for it -> default_branch master',
        s == 200 and creds.get('default_branch') == 'master',
        f'{s} {creds if s != 200 else creds.get("default_branch")}',
    )


def worker_survives_an_outbound_request(api, data_dir, log_path):
    """macOS only. The worker is a fork of a master that runs a second thread (the tether),
    and in such a child the first HTTP client to read the system proxy settings used to
    abort the process (`config/gunicorn_desktop.py`). Saving an API key makes the server
    validate it: a vendor client is built and dials. The server was started with
    `ANTHROPIC_BASE_URL` on a closed loopback port, so the attempt goes nowhere.

    CI runs on Linux, where a fork has no such rule: this step cannot fail there and is
    skipped. Only a run on a Mac catches a regression."""
    if sys.platform != 'darwin':
        print('  -  worker survives an outbound request: macOS only, skipped')
        return

    def worker():
        with open(os.path.join(data_dir, 'server.lock')) as f:
            return f.read().split()[-1]

    before = worker()
    s, proj = api.call(
        'POST',
        '/projects/',
        {
            'name': 'e2e-outbound',
            'harness_id': 'claude',
            'model_access': 'api_key',
        },
    )
    made = s == 200 and isinstance(proj, dict)
    base.check('a second project to hold an API key', made, f'{s} {proj}')
    if not made:
        return
    try:
        s, status = api.call(
            'PUT',
            f'/projects/{proj["id"]}/credentials/',
            {'anthropic_key': 'sk-ant-api03-e2e-FAKE'},
        )
    except OSError as exc:  # the worker died with the request in its hands
        s, status = 0, {'no response': repr(exc)}
    time.sleep(1)  # a worker that died is replaced, and named in the lock file, within this
    with open(log_path) as f:
        log = f.read()
    # Anthropic is not reachable from here, and that is not a refusal of the key: the
    # attempt is in the server's log, and the key reads saved and not checked.
    tried = (
        s == 200
        and 'could not be reached to check its credential' in log
        and (status.get('anthropic_set'), status.get('last_validation_error')) == (True, '')
    )
    base.check(
        'PUT /credentials/ {anthropic_key} -> the check was attempted, and a key Anthropic '
        'could not be reached about is saved, not rejected',
        tried,
        f'{s} {status}',
    )
    base.check(
        'macOS: the worker made an outbound attempt and is the same process',
        worker() == before and 'objc[' not in log,
        f'worker {before} -> {worker()}',
    )
