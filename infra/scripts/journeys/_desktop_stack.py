"""The backend's DESKTOP profile as the app starts it, for the journeys in this folder.

    python -m runner.tether gunicorn -c config/gunicorn_desktop.py config.wsgi
                                    (one SQLite file, no Postgres, Redis or celery)

One throwaway directory holds everything -- HOME, the data dir, the project's folder (a real
git repository with one commit on `main`, no remote) and the stub `claude`. The server and
every child are started from an EMPTY environment: nothing is read from any `.env`, the
caller's shell (keys, proxies, a real HOME) is not passed on, and every vendor and GitHub
address is a closed loopback port.

SIGNED IN AS THE APP IS: the shell signs the install's one user in with the token it started
the server with (`POST /api/devtools/auth/local-session/`). `boot()` does the same over HTTP,
so a regression in that door fails here with its own message.

NO MODEL RUNS. `claude` on PATH is the desktop e2e's protocol stub
(`infra/scripts/e2e_desktop_claude_stub.py`): a chat turn is a scripted answer, or the
vendor's refusal when the message says `STUB-AUTHFAIL`; the runner's print-mode calls fall
through to the worker stub (`e2e_kit.FAKE_CLAUDE`), which makes a real commit.

Python for the SERVER and the RUNNER: BACKEND_PY, else ./.venv, else this interpreter -- the
first that has django + gunicorn + cryptography + requests (the rule `e2e_desktop_backend.py`
uses). The interpreter running the tests need not be the same one.
"""

import http.cookiejar
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)
SCRIPTS = os.path.join(REPO_ROOT, 'infra', 'scripts')
BACKEND = os.path.join(REPO_ROOT, 'services', 'backend')
STUB_CLI = os.path.join(SCRIPTS, 'e2e_desktop_claude_stub.py')
MODEL = 'claude-haiku-4-5-20251001'
FAKE_TOKEN = 'sk-ant-oat01-journey-FAKE-not-a-real-token'

sys.path.insert(0, SCRIPTS)
import e2e_kit  # noqa: E402 -- the stub worker every desktop e2e shares
from _platform import (  # noqa: E402
    SERVER,
    SERVER_MODULE,
    WIN,
    clean_env,
    own_group,
    rmtree,
    stop_group,
    write_cli,
)

# The signed-in HTTP session of each running stack, by port.
_SESSIONS = {}


def backend_python():
    probe = f'import django, {SERVER_MODULE}, cryptography, requests'
    for cand in (
        os.environ.get('BACKEND_PY'),
        os.path.join(REPO_ROOT, '.venv', 'bin', 'python'),
        sys.executable,
    ):
        # A candidate that is not there is skipped, not run: a checkout with no ./.venv is normal.
        if not cand or not os.path.exists(cand):
            continue
        if subprocess.run([cand, '-c', probe], capture_output=True).returncode == 0:
            return cand
    return None


def free_port() -> int:
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Session:
    """The web UI's session: cookie jar, CSRF header, JSON bodies. No proxy, ever."""

    def __init__(self, origin):
        self.origin = origin
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(self.jar)
        )

    def call(self, method, path, body=None, headers=None, timeout=20):
        """The parsed JSON body. Raises urllib.error.HTTPError on a refusal, as a bare
        urlopen does, so a journey that expects one can catch it."""
        headers = {
            'Content-Type': 'application/json',
            'Referer': self.origin + '/',
            **(headers or {}),
        }
        csrf = next((c.value for c in self.jar if c.name == 'csrftoken'), '')
        if csrf:
            headers['X-CSRFToken'] = csrf
        data = None
        if body is not None or method in ('POST', 'PUT', 'PATCH'):
            data = json.dumps(body if body is not None else {}).encode()
        req = urllib.request.Request(
            f'{self.origin}{path}', data=data, headers=headers, method=method
        )
        with self.opener.open(req, timeout=timeout) as resp:
            raw = resp.read()
            return json.loads(raw) if raw else None

    def try_call(self, method, path, body=None):
        """(status, body) -- a refusal is an answer, not an exception."""
        try:
            return 200, self.call(method, path, body)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode('utf-8', 'replace')[:400]


def session(state) -> Session:
    return _SESSIONS[state['port']]


def git(state, *args, check=True) -> str:
    """git in the project's folder, with no global or system config."""
    return subprocess.run(
        ['git', '-c', 'user.name=e2e', '-c', 'user.email=e2e@test.com', *args],
        cwd=state['repo'],
        env={**state['clean'], 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'},
        check=check,
        capture_output=True,
        text=True,
    ).stdout.strip()


def orm(state, code: str):
    """Run `code` against the stack's database through the backend's own models, in a
    process of its own (`manage.py shell`), and return what it assigned to `out`.

    For the rows the web API has no door for: a finished conversation, a workstream that
    is behind or already shipped, a plan a model turn would have written. `pid` (the
    project id) and `project` are in scope; the server is running and sees the rows at
    once (one SQLite file, WAL)."""
    prelude = (
        'import json\n'
        'from django.utils import timezone\n'
        'from devtools.models import (DevToolsConversation, DevToolsMessage, DevToolsPlan,'
        ' DevToolsTicket, Project, RunSession)\n'
        f'pid = {int(state["pid"])}\n'
        'project = Project.objects.get(pk=pid)\n'
        'out = None\n'
    )
    r = subprocess.run(
        [
            state['py'],
            'manage.py',
            'shell',
            '-c',
            prelude + code + '\nprint("@@OUT@@" + json.dumps(out))',
        ],
        cwd=BACKEND,
        env=state['env'],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, (
        f'desktop stack: seeding failed:\n{r.stdout[-800:]}\n{r.stderr[-2000:]}'
    )
    line = next(ln for ln in reversed(r.stdout.splitlines()) if ln.startswith('@@OUT@@'))
    return json.loads(line[len('@@OUT@@') :])


# Defined inside an `orm()` script that names SEED_HELPERS first.
SEED_HELPERS = (
    '''
def mk_conv(title, stream_id, turns, pinned=False):
    """A conversation with `turns` = [(role, text), ...]; returns (conv id, [message ids])."""
    c = DevToolsConversation.objects.create(
        owner=project.owner, project=project, title=title, model=%r,
        stream_id=stream_id, pinned=pinned,
    )
    ids = [str(DevToolsMessage.objects.create(conversation=c, role=r, content=t).id) for r, t in turns]
    return str(c.id), ids
'''
    % MODEL
)


def boot(name='Journey', frontend_dist=None, fallback=None, extra_env=None) -> dict:
    """Server up, signed in, one LOCAL project created from the folder with a (made-up)
    Claude subscription token stored. Returns the state dict `shutdown()` takes.
    `extra_env` is laid over the server's env (e2e's real-model lane lets one vendor through)."""
    py = backend_python()
    assert py, (
        'desktop stack: no python with django + gunicorn + cryptography + requests — '
        'pip install -r services/backend/requirements.txt (or set BACKEND_PY=...)'
    )
    state = {'tmp': os.path.realpath(tempfile.mkdtemp(prefix='varic-journey-')), 'py': py}
    try:
        _boot(state, name, frontend_dist, fallback, extra_env or {})
        return state
    except BaseException:
        # A boot that failed half way must not leave a server or a temp dir behind: the
        # caller never got a state to shut down.
        shutdown(state)
        raise


def _boot(state, name, frontend_dist, fallback, extra_env):
    tmp, py = state['tmp'], state['py']
    home, data, repo, scratch, binhome, stub_dir = (
        os.path.join(tmp, n) for n in ('home', 'data', 'repo', 'tmp', 'bin', 'stub')
    )
    for path in (home, data, repo, scratch, binhome, stub_dir):
        os.makedirs(path)
    port = free_port()
    origin = f'http://127.0.0.1:{port}'
    closed = f'http://127.0.0.1:{free_port()}'
    clean = clean_env(py, home, scratch)
    env = {
        **clean,
        'DJANGO_SETTINGS_MODULE': 'config.settings_desktop',
        'VARIC_DATA_DIR': data,
        'VARIC_PORT': str(port),
        'VARIC_INSTALL_SECRET': secrets.token_hex(32),
        'VARIC_HOST_TOKEN': secrets.token_urlsafe(32),  # minted per run, as the app does
        'PYTHONPATH': os.path.join(REPO_ROOT, 'services'),  # `runner.tether`
        'VARIC_FRONTEND_DIST': frontend_dist or os.path.join(tmp, 'no-dist'),
        'PATH': binhome + os.pathsep + clean['PATH'],
        # Nothing leaves this machine: every vendor and GitHub call dials a closed port.
        'ANTHROPIC_BASE_URL': closed,
        'OPENAI_BASE_URL': closed,
        'HTTPS_PROXY': closed,
        'NO_PROXY': '127.0.0.1,localhost',
        **extra_env,
    }
    state.update(
        clean=clean,
        env=env,
        port=port,
        origin=origin,
        repo=repo,
        binhome=binhome,
        stub_dir=stub_dir,
    )

    # `claude`: the protocol stub for the Agent SDK's calls; the runner's print-mode calls
    # fall through to the worker stub. What the stub needs is written into the wrapper, so
    # it does not depend on its caller's environment.
    worker = os.path.join(binhome, 'claude-worker')
    with open(worker, 'w') as f:
        f.write(e2e_kit.FAKE_CLAUDE)
    os.chmod(worker, 0o755)
    if fallback is None and not WIN:  # the worker stub is bash, and no runner runs on Windows
        fallback = worker
    stub_env = {'E2E_STUB_DIR': stub_dir, **({'E2E_STUB_FALLBACK': fallback} if fallback else {})}
    write_cli(binhome, 'claude', py, STUB_CLI, stub_env)

    # 1. The folder the project is created from: a real repository, one commit on main.
    git(state, 'init', '-q', '-b', 'main')
    git(state, 'config', 'commit.gpgsign', 'false')
    with open(os.path.join(repo, 'README.md'), 'w') as f:
        f.write('seed\n')
    git(state, 'add', '-A')
    git(state, 'commit', '-q', '-m', 'init')

    # 2. A fresh data dir, then the server exactly as the app starts it.
    for args in (('migrate', '--noinput'), ('ensure_local_user',)):
        r = subprocess.run(
            [py, 'manage.py', *args], cwd=BACKEND, env=env, capture_output=True, text=True
        )
        assert r.returncode == 0, f'desktop stack: manage.py {args[0]} failed: {r.stderr[-800:]}'
    state['log'] = open(os.path.join(tmp, 'server.log'), 'w')  # noqa: SIM115 -- closed in shutdown
    state['proc'] = subprocess.Popen(
        [py, '-m', 'runner.tether', *SERVER],
        cwd=BACKEND,
        env=env,
        stdin=subprocess.PIPE,  # the tether: held open for as long as this process lives
        stdout=state['log'],
        stderr=subprocess.STDOUT,
        **own_group(),  # master + worker, nothing else
    )
    web = _SESSIONS[port] = Session(origin)
    deadline, last = time.time() + 40, ''
    while time.time() < deadline and state['proc'].poll() is None:
        try:
            web.call('GET', '/api/devtools/csrf/', timeout=5)
            break
        except (urllib.error.URLError, ConnectionError, OSError) as e:
            last = str(e)
            time.sleep(0.25)
    else:
        raise AssertionError(
            f'backend (desktop profile) did not come up on :{port} ({last})\n{server_log(state)[-2000:]}'
        )

    # 3. Sign in through the app's own door.
    web.call(
        'POST',
        '/api/devtools/auth/local-session/',
        {},
        headers={'X-Varic-Host-Token': env['VARIC_HOST_TOKEN']},
    )

    # 4. A LOCAL project from the folder -- what "Add project" does. Its rulebook scan and
    #    its setup are off: neither is what these journeys are about, and both start work.
    proj = web.call(
        'POST',
        '/api/devtools/projects/',
        {
            'name': name,
            'execution_mode': 'local',
            'repo_path': repo,
            'rulebook_enabled': False,
            'setup_enabled': False,
            # The AI is chosen, as the create wizard always does: a project with none
            # refuses every run ("No AI chosen…"). Claude, paid by the subscription below.
            'harness_id': 'claude',
            'model_access': 'subscription',
        },
    )
    state['pid'] = proj['id']
    # Connected, as a project that works is: a Claude subscription token is stored. A
    # project with none has every chat turn refused: the message is kept, nothing answers.
    web.call(
        'PUT',
        f'/api/devtools/projects/{proj["id"]}/credentials/',
        {'claude_oauth_token': FAKE_TOKEN},
    )


#: Every vendor Varic's own loop can dial (`llm_core.providers.base._BASE_URLS`).
VENDOR_URLS = ('ANTHROPIC', 'OPENAI', 'GOOGLE', 'OPENROUTER')


def start_runner(state):
    """The real runner for the project, with the environment the desktop shell gives it
    (`apps/desktop/lib/spawnargs.js` `runnerSpawn`) -- VARIC_BASE_BRANCH=1 above all, without
    which a workstream's ticket runs on a per-job branch and Ship finds nothing. No model
    credential is in it: the project's own arrives through the runner's credential fetch."""
    token = session(state).call('GET', f'/api/devtools/runner-token/?project_id={state["pid"]}')[
        'token'
    ]
    closed = f'http://127.0.0.1:{free_port()}'
    tag = f'-journey-{os.getpid()}-{state["port"]}'
    state['runner_tag'] = tag
    return subprocess.Popen(
        [
            state['py'],
            '-m',
            'runner.main',
            'start',
            '--token',
            token,
            '--base-url',
            state['origin'],
        ],
        cwd=state['tmp'],
        env={
            # Nothing leaves this machine: Varic's own loop dials a closed port for every
            # vendor unless the journey points one at its fake (in `clean`, which wins).
            **{f'VARIC_{v}_BASE_URL': closed for v in VENDOR_URLS},
            **state['clean'],
            'PATH': state['binhome'] + os.pathsep + state['clean']['PATH'],
            'PYTHONPATH': os.path.join(REPO_ROOT, 'services'),
            'VARIC_LOCAL_REPO': state['repo'],
            'VARIC_RUN_DB': '0',
            'VARIC_BASE_BRANCH': '1',
            'VARIC_ORCHESTRATOR': 'python',
            'VARIC_BARE_WORKER': '0',
            'VARIC_CONTEXT_PACK': '0',
            'VARIC_TAG': tag,
        },
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,  # so stopping it takes the stub it started with it
    )


def stop_runner(runner) -> str:
    """Stop the runner's whole process group; returns what it printed."""
    stop_group(runner, timeout=10)
    try:
        return runner.communicate(timeout=10)[0] or ''
    except (subprocess.TimeoutExpired, ValueError):
        return ''


def poll(fn, timeout, runner=None):
    """`fn()` until truthy, the timeout, or the runner's death. The truthy value, or None."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        val = fn()
        if val:
            return val
        if runner is not None and runner.poll() is not None:
            return fn() or None
        time.sleep(1)
    return None


def server_log(state) -> str:
    """The server's whole log so far -- what a failing journey prints."""
    if state.get('log') and not state['log'].closed:
        state['log'].flush()
    try:
        with open(os.path.join(state['tmp'], 'server.log')) as f:
            return f.read()
    except OSError:
        return '(no server log)'


def shutdown(state) -> None:
    proc = state.get('proc')
    if proc:
        # The whole group (master + worker), and only it: it was started in its own session.
        stop_group(proc, timeout=6)
        if proc.stdin:
            proc.stdin.close()
    if state.get('log'):
        state['log'].close()
        keep = os.environ.get('E2E_KEEP_LOGS')  # a developer chasing a failure
        if keep and os.path.isdir(keep):
            shutil.copy(os.path.join(state['tmp'], 'server.log'), keep)
    _SESSIONS.pop(state.get('port'), None)
    # The runner's own scratch is keyed by VARIC_TAG, which only this stack used.
    tag = state.get('runner_tag')
    if tag:
        for name in os.listdir('/tmp'):
            if name.startswith('varic-') and tag in name:
                path = os.path.join('/tmp', name)
                shutil.rmtree(path, ignore_errors=True) if os.path.isdir(path) else os.remove(path)
    if state.get('tmp'):
        rmtree(state['tmp'])
