#!/usr/bin/env python3
"""The backend's DESKTOP profile, end to end: a rulebook learned from the folder as it is,
one ticket to `done` on a stored subscription token, then a clean quit.

`e2e_local.py` drives the orchestrator the desktop app runs today. This drives what replaces
it -- the Django backend itself under `config.settings_desktop`, started the way the app
will start it:

    python -m proc_core.tether gunicorn -c config/gunicorn_desktop.py config.wsgi
                                              (SQLite file, no Postgres/Redis/celery)
      -> the interface: `/` carries the globals the UI reads, an asset is served, an unknown
         `/api/` path is a JSON 404
      -> WEB API: login -> create a personal project from a folder (`repo_path`)
      -> the app's own question, "what runs here?": the project, its folder, its runner token
      -> store a (fake) Claude subscription token for it
      -> the folder is on a feature branch with uncommitted work: the real runner claims the
         rulebook scan, the rulebook goes `ready`, and nothing under the folder changed;
         kill -9 the box agent mid-scan and the scan runs again (`e2e_desktop_scan.py`)
      -> create a ticket, press Run
      -> the real runner subprocess, with the stub `claude` from e2e_kit.py
      -> assert: ticket done; the worker was handed the stored token and no API key, with
         the ambient-login escape hatch OFF; a branch is left; the folder itself is untouched
      -> chat and ticket extraction on the subscription: the backend starts the CLI for
         one turn, sandboxed; an API-key project still goes to the vendor (`e2e_desktop_chat.py`)
      -> chat on a ChatGPT model and on a connected server, over HTTP with the project's
         own key (`e2e_desktop_chat_vendors.py`)
      -> setup with the app's box agent as a real child process (`e2e_desktop_setup.py`)
      -> a workflow's classify and review steps on the subscription; app-env, a provider
         key, the GitHub token and a model server stored over HTTP reach what uses them
         (`e2e_desktop_workflow.py`)
      -> Stop a running ticket; delete one mid-run and restart the server (`e2e_desktop_stop.py`)
      -> a review that could not run: done, and it says so (`e2e_desktop_review.py`)
      -> SIGTERM the server and assert every process of it is gone inside 5 seconds
         (the desktop app SIGKILLs at 5)

Everything lives in one temp dir, HOME included; nothing is read from any `.env` and the
caller's environment is not passed on. The token is a made-up string and the stub never
calls out.

Usage:
    python infra/scripts/e2e_desktop_backend.py
Python for the server and the runner: BACKEND_PY, else ./.venv, else this interpreter --
the first that has django + gunicorn + cryptography + requests. None is RED, never a skip.
"""

import http.cookiejar
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import e2e_desktop_chat as chat  # noqa: E402 -- chat on the subscription (stub CLI)
import e2e_desktop_chat_vendors as vendors  # noqa: E402 -- chat on ChatGPT / a connected server
import e2e_desktop_review as review  # noqa: E402 -- a ticket whose review could not run
import e2e_desktop_scan as scan  # noqa: E402 -- the rulebook-scan half of this journey
import e2e_desktop_setup as setup  # noqa: E402 -- setup with the real box-agent child
import e2e_desktop_stop as stopping  # noqa: E402 -- Stop, and delete mid-run; the server's start
import e2e_desktop_ui as ui  # noqa: E402 -- the interface and what the app asks the server
import e2e_desktop_workflow as workflow  # noqa: E402 -- workflow steps; stored secrets
import e2e_kit as base  # noqa: E402 -- the stub worker and the check/port/git helpers

REPO_ROOT = base.REPO_ROOT
BACKEND = os.path.join(REPO_ROOT, 'services', 'backend')
TOKEN = 'sk-ant-oat01-e2e-desktop-FAKE-not-a-real-token'
EMAIL, PASSWORD = 'e2e@example.com', 'e2e-Passw0rd-not-real'
QUIT_WITHIN_S = 5.0

# e2e_kit's stub: started as the rulebook auditor it answers as one; otherwise it first
# writes down the credentials it was started with.
STUB_CLAUDE = base.FAKE_CLAUDE.replace(
    'set -e\n',
    'set -e\n' + scan.STUB_AUDITOR + "printf '%s\\n%s\\n' "
    '"${CLAUDE_CODE_OAUTH_TOKEN:-}" "${ANTHROPIC_API_KEY:-}" '
    '> "$E2E_WORKER_SAW"\n' + stopping.STUB_HOLD + review.STUB_REFUSED,
    1,
)


def backend_python():
    probe = 'import django, gunicorn, cryptography, requests'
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


class Api:
    """The web UI's session: cookie jar, CSRF header, JSON bodies. No proxy, ever."""

    def __init__(self, origin):
        self.origin = origin
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(self.jar)
        )

    def call(self, method, path, body=None, bearer=None, headers=None, root='/api/devtools'):
        headers = {
            'Content-Type': 'application/json',
            'Referer': self.origin + '/',
            **(headers or {}),
        }
        if bearer:
            headers['Authorization'] = f'Bearer {bearer}'
        csrf = next((c.value for c in self.jar if c.name == 'csrftoken'), '')
        if csrf:
            headers['X-CSRFToken'] = csrf
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            f'{self.origin}{root}{path}', data=data, headers=headers, method=method
        )
        try:
            with self.opener.open(req, timeout=20) as resp:
                raw = resp.read()
                return resp.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode('utf-8', 'replace')[:300]


def sign_in(api, py, env) -> str:
    """Give `api` a signed-in session and say how. The desktop profile's own door when the
    tree has it (`ensure_local_user` + the host-token session); otherwise an account made
    from the command line and the password form."""

    def manage(*args, **kw):
        return subprocess.run(
            [py, 'manage.py', *args], cwd=BACKEND, env=env, capture_output=True, text=True, **kw
        )

    if manage('help', 'ensure_local_user').returncode == 0:
        made = manage('ensure_local_user')
        base.check('ensure_local_user', made.returncode == 0, made.stderr[-400:])
        s, _ = api.call(
            'POST',
            '/auth/local-session/',
            {},
            headers={'X-Varic-Host-Token': env['VARIC_HOST_TOKEN']},
        )
        base.check('POST /auth/local-session/ with the host token -> 200', s == 200, f'{s}')
        return 'local-session'
    made = manage('bootstrap_admin', '--email', EMAIL, '--password-stdin', input=PASSWORD + '\n')
    base.check('create the account', made.returncode == 0, made.stderr[-400:])
    s, _ = api.call('POST', '/login/', {'email': EMAIL, 'password': PASSWORD})
    base.check('POST /login/ -> 200', s == 200, f'{s}')
    return 'password'


def gone(pgid) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    return False


def main():
    py = backend_python()
    if py is None:
        print('✗ no python with django + gunicorn + cryptography + requests.')
        print('  run: pip install -r services/backend/requirements.txt   (or set BACKEND_PY=...)')
        return 1

    tmp = os.path.realpath(tempfile.mkdtemp(prefix='varic-e2e-desktop-'))
    home, data, binhome, repo = (os.path.join(tmp, n) for n in ('home', 'data', 'bin', 'repo'))
    for path in (home, data, binhome, repo, os.path.join(tmp, 'tmp')):
        os.makedirs(path)
    saw, scan_saw = os.path.join(tmp, 'worker_saw.txt'), os.path.join(tmp, 'scan_saw.txt')
    stub_dir = os.path.join(tmp, 'stub')
    os.makedirs(stub_dir)
    tag = f'-e2e-desktop-{os.getpid()}'
    port, vendor_port, openai_port = base.free_port(), base.free_port(), base.free_port()
    origin = f'http://127.0.0.1:{port}'
    # Built from nothing: the developer's shell (keys, proxies, a stray LOG_STORE_ROOT)
    # reaches neither the server nor the runner.
    clean = {
        'PATH': os.pathsep.join([os.path.dirname(py), '/usr/local/bin', '/usr/bin', '/bin']),
        'HOME': home,
        'TMPDIR': os.path.join(tmp, 'tmp'),
        'LANG': 'en_US.UTF-8',
        'PYTHONDONTWRITEBYTECODE': '1',
        'PYTHONUNBUFFERED': '1',
    }
    server_env = {
        **clean,
        'DJANGO_SETTINGS_MODULE': 'config.settings_desktop',
        'VARIC_DATA_DIR': data,
        'VARIC_PORT': str(port),
        'VARIC_INSTALL_SECRET': secrets.token_hex(32),
        'VARIC_HOST_TOKEN': secrets.token_urlsafe(32),  # minted per run, as the app does
        'PYTHONPATH': os.path.join(REPO_ROOT, 'services'),  # `proc_core.tether`
        'VARIC_FRONTEND_DIST': os.path.join(tmp, 'dist'),
        # A closed port: the one vendor call step 5b causes goes nowhere. The chat step
        # serves a fake vendor on it for one turn, then closes it again.
        'ANTHROPIC_BASE_URL': f'http://127.0.0.1:{vendor_port}',
        # Where this server finds OpenAI: closed too, but for the ChatGPT chat turn.
        'VARIC_OPENAI_BASE_URL': f'http://127.0.0.1:{openai_port}',
        # And nothing else leaves this machine: a check of a stored (fake) GitHub token
        # is sent to the same closed port instead of to GitHub.
        'HTTPS_PROXY': f'http://127.0.0.1:{base.free_port()}',
        'NO_PROXY': '127.0.0.1,localhost',
        # The `claude` the backend starts for a chat turn is the stub, which writes down
        # how it was started. And a key in the app's environment, which must pay for nothing.
        'PATH': binhome + os.pathsep + clean['PATH'],
        'ANTHROPIC_API_KEY': 'sk-ant-api03-AMBIENT-in-the-apps-environment',
    }
    server = runner = None
    server_log = open(os.path.join(tmp, 'server.log'), 'w')  # noqa: SIM115 -- closed in finally
    try:
        # --- 1. The folder the project is created from: a real repo, no remote ---------
        git_env = {**clean, 'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_NOSYSTEM': '1'}

        def git(*args):
            return subprocess.run(
                ['git', '-c', 'user.name=e2e', '-c', 'user.email=e2e@test.com', *args],
                cwd=repo,
                env=git_env,
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()

        git('init', '-q', '-b', 'main')
        git('config', 'commit.gpgsign', 'false')
        with open(os.path.join(repo, 'README.md'), 'w') as f:
            f.write('seed\n')
        git('add', '-A')
        git('commit', '-q', '-m', 'init')
        scan.work_in_progress(repo, git)
        base_head, base_status = git('rev-parse', 'HEAD'), git('status', '--porcelain')

        chat.install_stub(binhome, py, STUB_CLAUDE, stub_dir)

        # --- 2. A fresh data dir: migrate, one account -------------------------------
        print('== Desktop profile: migrate a fresh SQLite file, boot gunicorn ==')
        migrate = subprocess.run(
            [py, 'manage.py', 'migrate', '--noinput'],
            cwd=BACKEND,
            env=server_env,
            capture_output=True,
            text=True,
        )
        base.check('migrate from zero on SQLite', migrate.returncode == 0, migrate.stderr[-400:])

        # --- 3. The server, exactly as the app starts it -----------------------------
        server = stopping.boot(py, server_env, server_log)
        api = Api(origin)
        up = stopping.wait_up(api, server)
        base.check('gunicorn -c config/gunicorn_desktop.py answers', up, f'exit={server.poll()}')
        if not up:
            return 1
        ui.interface_is_served(origin, server_env['VARIC_FRONTEND_DIST'])

        # --- 4. What the UI does ---------------------------------------------------
        print('\n== Web API flow ==')
        door = sign_in(api, py, server_env)
        print(f'        (signed in through: {door})')
        s, proj = api.call(
            'POST',
            '/projects/',
            {
                'name': 'e2e-desktop',
                'repo_path': repo,
                'rulebook_enabled': True,
                # The AI is chosen, as the create wizard always does: Claude on the
                # subscription token stored below. With none, every run is refused.
                'harness_id': 'claude',
                'model_access': 'subscription',
            },
        )
        created = s == 200 and isinstance(proj, dict)
        base.check(
            'POST /projects/ {repo_path} -> a project on the subscription',
            created and proj['model_access'] == 'subscription',
            f'{s} {proj}',
        )
        if not created:
            return 1
        pid = proj['id']
        s, status = api.call('PUT', f'/projects/{pid}/credentials/', {'claude_oauth_token': TOKEN})
        base.check(
            'PUT /credentials/ {claude_oauth_token} -> stored, and never echoed',
            s == 200 and status.get('subscription_set') is True and TOKEN not in json.dumps(status),
            f'{s} {status}',
        )
        s, tok = api.call('GET', f'/runner-token/?project_id={pid}')
        runner_token = tok['token'] if s == 200 else ''
        base.check('GET /runner-token/ -> the project runner token', bool(runner_token), f'{s}')
        ui.app_is_told_what_runs_here(
            origin, server_env['VARIC_HOST_TOKEN'], pid, repo, runner_token
        )
        s, creds = Api(origin).call('GET', '/runner/credentials/', bearer=runner_token)
        base.check(
            'runner/credentials/ -> auth_mode subscription + the stored token, no API key',
            s == 200
            and (creds['auth_mode'], creds['oauth_token'], creds['anthropic_key'])
            == ('subscription', TOKEN, None),
            f'{s}',
        )

        ui.a_master_folder_is_recorded_as_master(
            api, Api(origin), os.path.join(tmp, 'master-repo'), git_env
        )
        # --- 5. The real runner, with the environment the desktop shell gives it
        # (`apps/desktop/lib/spawnargs.js` `runnerSpawn`); the dev ambient-login escape is
        # deliberately absent ---
        runner_env = {
            **clean,
            'PATH': binhome + os.pathsep + clean['PATH'],
            'PYTHONPATH': os.path.join(REPO_ROOT, 'services'),
            'VARIC_LOCAL_REPO': repo,
            'VARIC_RUN_DB': '0',
            'VARIC_ORCHESTRATOR': 'python',
            'VARIC_BARE_WORKER': '0',
            'VARIC_CONTEXT_PACK': '0',
            'VARIC_TAG': tag,
            'E2E_WORKER_SAW': saw,
        }

        def start_runner(extra):
            return subprocess.Popen(
                [py, '-m', 'runner.main', 'start', '--token', runner_token, '--base-url', origin],
                cwd=tmp,
                env={**runner_env, **extra},
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                start_new_session=True,  # so a kill takes the stub it started with it
            )

        def start_scan_agent():
            """The app's box agent, started as the app starts it: a fresh token each time."""
            _, rows = setup.mint(origin, server_env['VARIC_HOST_TOKEN'])
            box, log = os.path.join(tmp, 'scan-box'), os.path.join(tmp, 'scan-agent.log')
            agent = setup.Agent(py, origin, clean, binhome, box, log, kinds='rulebook_scan')
            agent.start(rows[0]['token'])
            return agent

        budget = int(os.environ.get('E2E_BUDGET_S') or 90)
        before = scan.scan_leaves_the_folder_alone(
            api, pid, repo, git, start_scan_agent, scan_saw, budget
        )
        scan.killed_scan_is_requeued(
            api, pid, repo, git, start_scan_agent, os.path.join(tmp, 'scan_hold'), before, budget
        )

        print('\n== Ticket (real runner subprocess, stub claude worker, no ambient login) ==')
        s, ticket = api.call(
            'POST',
            f'/tickets/?project_id={pid}',
            {
                'type': 'feature',
                'prerequisites': [],
                'what_to_do': 'add a hello file',
                'acceptance_criteria': ['HELLO_E2E.txt exists'],
                'notes': '',
            },
        )
        base.check('POST /tickets/ -> ready', s == 200 and ticket.get('status') == 'ready', f'{s}')
        tid = ticket['id']
        s, _ = api.call('POST', f'/tickets/{tid}/run/?project_id={pid}')
        base.check('POST /tickets/{id}/run/ -> queued', s == 200, f'{s}')

        runner = start_runner({})
        terminal, row = None, {}
        deadline = time.time() + budget
        while time.time() < deadline and runner.poll() is None:
            s, rows = api.call('GET', f'/tickets/?project_id={pid}')
            row = next((r for r in rows if r['id'] == tid), {}) if s == 200 else {}
            if row.get('status') in ('done', 'blocked'):
                terminal = row['status']
                break
            time.sleep(1)
        rout = scan.stop(runner)
        base.check(
            f'ticket status == done within {budget}s',
            terminal == 'done',
            f'got {terminal} last_run_note={row.get("last_run_note")!r}',
        )
        if terminal != 'done':
            print('---- runner output (last 60 lines) ----')
            print('\n'.join(rout.splitlines()[-60:]))
        seen = open(saw).read().split('\n') if os.path.exists(saw) else ['', '']
        base.check(
            'the worker was handed the STORED token and no API key',
            seen[:2] == [TOKEN, ''],
            f'worker saw oauth={bool(seen[0])} api_key={bool(seen[1:] and seen[1])}',
        )
        branches = [b.strip('* ').strip() for b in git('branch').splitlines() if b.strip()]
        left = [b for b in branches if re.fullmatch(r'(feat|fix)/.+-j\d+', b)]
        base.check(
            'a job branch (feat|fix/<slug>-j<n>) is left in the folder, and no run branch',
            len(left) == 1 and not [b for b in branches if b.startswith('runner/')],
            f'{branches}',
        )
        base.check(
            'the folder itself is untouched: same HEAD, same uncommitted edit',
            (git('rev-parse', 'HEAD'), git('status', '--porcelain')) == (base_head, base_status),
            git('status', '--porcelain'),
        )

        # --- 5-stop. Stop a running ticket; delete one mid-run, then restart the server ---
        def reboot():
            os.killpg(server.pid, signal.SIGTERM)
            server.wait(timeout=15)
            again = stopping.boot(py, server_env, server_log)
            base.check('the server is back after a restart', stopping.wait_up(api, again))
            return again

        db = os.path.join(data, 'varic.sqlite3')
        server = stopping.journey(api, pid, start_runner, db, tmp, budget, reboot)
        review.journey(api, pid, start_runner, db, budget, tid)

        # --- 5a. Chat on the subscription, then setup with the real box agent -----------
        keyed = setup.chat_and_setup(
            chat, py, api, pid, repo, git, TOKEN, tmp, clean, binhome, vendor_port, server_env
        )
        # --- 5a+. Chat on ChatGPT and on a connected server: HTTP, no CLI ----------------
        vendors.journey(api, repo, openai_port, os.path.join(tmp, 'stub'))
        # --- 5a'. Workflow steps on the subscription; what Settings stores reaches a job --
        if keyed:
            workflow.journey(api, pid, TOKEN, os.path.join(tmp, 'stub'), server_log.name)
            workflow.stored_reaches_the_job(api, Api(origin), keyed, base.free_port())

        # --- 5b. An outbound request does not cost the worker its life (macOS) ----------
        ui.worker_survives_an_outbound_request(api, data, os.path.join(tmp, 'server.log'))

        # --- 6. Quit: SIGTERM, and everything is gone before the app would SIGKILL -----
        print('\n== Quit ==')
        pgid = os.getpgid(server.pid)
        started = time.monotonic()
        server.send_signal(signal.SIGTERM)
        while time.monotonic() - started < QUIT_WITHIN_S + 5 and not (
            server.poll() is not None and gone(pgid)
        ):
            time.sleep(0.05)
        took = time.monotonic() - started
        base.check(
            f'SIGTERM -> master and worker gone inside {QUIT_WITHIN_S:.0f}s',
            server.poll() is not None and gone(pgid) and took < QUIT_WITHIN_S,
            f'took {took:.2f}s exit={server.poll()}',
        )
        print(f'        (gone {took:.2f}s after SIGTERM)')
        try:
            urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                origin + '/api/devtools/csrf/', timeout=2
            )
            listening = True
        except OSError:
            listening = False
        base.check('nothing is listening on the port any more', not listening)
    finally:
        if runner is not None and runner.poll() is None:
            scan.stop(runner, signal.SIGKILL)
        if server is not None:
            try:
                os.killpg(server.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            server.wait(timeout=10)
        server_log.close()
        if os.environ.get('E2E_KEEP_LOGS'):  # a developer chasing a failure
            for name in ('server.log', 'agent.log'):
                if os.path.exists(os.path.join(tmp, name)):
                    shutil.copy(os.path.join(tmp, name), os.environ['E2E_KEEP_LOGS'])
        if base.FAIL:
            print('---- server log (last 40 lines) ----')
            with open(os.path.join(tmp, 'server.log')) as f:
                print(''.join(f.readlines()[-40:]))
        # The runner's own scratch is keyed by VARIC_TAG, which only this run used.
        for name in os.listdir('/tmp'):
            if name.startswith('varic-') and tag in name:
                path = os.path.join('/tmp', name)
                shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
        shutil.rmtree(tmp, ignore_errors=True)

    print(f'\n==== {base.PASS} passed, {base.FAIL} failed ====')
    return 0 if base.FAIL == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
