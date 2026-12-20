#!/usr/bin/env python3
"""The backend's DESKTOP profile across a kill -9: after a restart nothing says running
that is not, and work that never started is run once.

Background work on the desktop runs on threads of the one server process, and the app
SIGKILLs that process five seconds after asking it to quit. This kills real processes at
the two moments that matter and then boots the server the way the app does
(`gunicorn -c config/gunicorn_desktop.py`):

    process 1  submits a workflow inside a transaction and is killed -9 at the instant the
               commit hands the job to the pool: the job is `queued`, nothing has run
    process 2  starts a workflow and is killed -9 while its first step is executing: the
               job, the workflow run and the step all say `running`
    boot A     -> the queued workflow runs: exactly one run of it, `done`
               -> the run that was mid-step is `failed` with "Interrupted by an app
                  restart ...", and so is its step; the web API shows exactly that
               -> it is NOT run again (a second pass is double spend)
    kill -9 the server, boot B
               -> a different boot id; still exactly one run of each; nothing `running`

Processes 1 and 2 are `manage.py shell` on the same data folder, because the two moments
cannot be hit from outside a process: 1 replaces the hand-off to the pool with a SIGKILL
of itself, 2 makes the trigger step block so this script can kill it mid-step. Every row
they leave is written by the product's own `background.submit` and workflow executor.

Everything lives in one temp dir, HOME included; nothing is read from any `.env` and the
caller's environment is not passed on. No model, no network.

Usage:
    python infra/scripts/e2e_desktop_durability.py
Python: BACKEND_PY, else ./.venv, else this interpreter (see e2e_desktop_backend.py).
"""

import json
import os
import re
import secrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import e2e_desktop_backend as desk  # noqa: E402 -- the session client and python lookup
import e2e_kit as base  # noqa: E402 -- check / free_port

BACKEND = desk.BACKEND
SENTENCE = 'Interrupted by an app restart — the run did not finish. Run it again.'
TASK = 'agentbuilder.tasks.run_workflow_task'

SEED = """
import os, signal, time
from django.db import transaction
from core import background
from agentbuilder import rb_nodes
from agentbuilder.models import WorkflowDefinition
from agentbuilder.tasks import run_workflow_task
from devtools.models import Project

project = Project.objects.get(pk={project})
definition = WorkflowDefinition.objects.create(
    owner=project.owner, project=project, name={name!r},
    nodes=[{{'id': 'start', 'type': 'trigger', 'config': {{'cfg': {{}}}}}}], edges=[],
)
print('DEFINITION', definition.id, flush=True)
"""
# Killed at the instant the committed job would reach the pool.
DIE_QUEUED = """
background.enqueue = lambda *job: os.kill(os.getpid(), signal.SIGKILL)
with transaction.atomic():
    background.submit(run_workflow_task, definition.id, {{'via': 'e2e'}})
"""
# Its one step says where it is and then never returns; the script kills the process.
DIE_RUNNING = """
def block(self, ctx):
    open({mark!r}, 'w').close()
    time.sleep(600)
rb_nodes.TriggerExec.run = block
background.submit(run_workflow_task, definition.id, {{'via': 'e2e'}})
time.sleep(600)
"""


def main():
    py = desk.backend_python()
    if py is None:
        print('✗ no python with django + gunicorn + cryptography + requests.')
        print('  run: pip install -r services/backend/requirements.txt   (or set BACKEND_PY=...)')
        return 1

    tmp = os.path.realpath(tempfile.mkdtemp(prefix='varic-e2e-durability-'))
    home, data, scratch, repo = (os.path.join(tmp, n) for n in ('home', 'data', 'tmp', 'repo'))
    for path in (home, data, scratch, repo):
        os.makedirs(path)
    subprocess.run(['git', 'init', '-q', '-b', 'main', repo], check=True)
    port = base.free_port()
    origin = f'http://127.0.0.1:{port}'
    env = {
        'PATH': os.pathsep.join([os.path.dirname(py), '/usr/bin', '/bin']),
        'HOME': home,
        'TMPDIR': scratch,
        'LANG': 'en_US.UTF-8',
        'PYTHONDONTWRITEBYTECODE': '1',
        'PYTHONUNBUFFERED': '1',
        'DJANGO_SETTINGS_MODULE': 'config.settings_desktop',
        'VARIC_DATA_DIR': data,
        'VARIC_PORT': str(port),
        'VARIC_INSTALL_SECRET': secrets.token_hex(32),
        'VARIC_HOST_TOKEN': secrets.token_hex(32),
    }
    log_path = os.path.join(tmp, 'server.log')
    children = []

    def spawn(args, **kw):
        child = subprocess.Popen(args, cwd=BACKEND, env=env, start_new_session=True, **kw)
        children.append(child)
        return child

    def manage(*args):
        return subprocess.run(
            [py, 'manage.py', *args], cwd=BACKEND, env=env, capture_output=True, text=True
        )

    def rows(sql, *params):
        db = sqlite3.connect(os.path.join(data, 'varic.sqlite3'), timeout=10)
        try:
            return db.execute(sql, params).fetchall()
        finally:
            db.close()

    def jobs():
        return rows('SELECT state, attempts, boot_id, error FROM core_backgroundjob ORDER BY id')

    def runs_of(definition):
        return rows(
            'SELECT id, status, error FROM agentbuilder_workflowrun WHERE definition_id = ?',
            definition,
        )

    def boot(api):
        """Start the server as the app does; returns (process, its boot id)."""
        with open(log_path, 'a') as log:
            server = spawn(
                [py, '-m', 'gunicorn', '-c', 'config/gunicorn_desktop.py', 'config.wsgi'],
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        deadline = time.time() + 40
        while time.time() < deadline and server.poll() is None:
            try:
                if api.call('GET', '/csrf/')[0] == 200:
                    break
            except OSError:
                pass
            time.sleep(0.1)
        with open(log_path) as log:
            ids = re.findall(r'varic\.boot_sweep: boot ([0-9a-f]{32}):', log.read())
        return server, (ids[-1] if ids else None)

    def kill9(child):
        os.killpg(os.getpgid(child.pid), signal.SIGKILL)
        child.wait(timeout=10)

    try:
        print('== A fresh data folder, one user, one project ==')
        migrate = manage('migrate', '--noinput')
        base.check('migrate from zero on SQLite', migrate.returncode == 0, migrate.stderr[-400:])
        api = desk.Api(origin)
        first, _ = boot(api)
        desk.sign_in(api, py, env)
        s, project = api.call('POST', '/projects/', {'name': 'durable', 'repo_path': repo})
        base.check('POST /projects/ -> 200', s == 200, f'{s} {project}')
        if s != 200:
            return 1
        kill9(first)

        print('\n== Process 1: killed -9 with a workflow committed but not started ==')
        seed = SEED.format(project=project['id'], name='queued at the kill')
        one = subprocess.run(
            [py, 'manage.py', 'shell', '--no-imports', '-c', seed + DIE_QUEUED.format()],
            cwd=BACKEND,
            env=env,
            capture_output=True,
            text=True,
        )
        base.check(
            'process 1 died by SIGKILL', one.returncode == -signal.SIGKILL, one.stderr[-400:]
        )
        queued_def = int(re.search(r'DEFINITION (\d+)', one.stdout).group(1))
        base.check(
            'it left one job `queued`, never started, and no workflow run',
            [j[:2] for j in jobs()] == [('queued', 0)] and runs_of(queued_def) == [],
            f'{jobs()} {runs_of(queued_def)}',
        )

        print('\n== Process 2: killed -9 while a workflow step is executing ==')
        mark = os.path.join(tmp, 'step-is-running')
        seed = SEED.format(project=project['id'], name='running at the kill')
        two = spawn(
            [py, 'manage.py', 'shell', '--no-imports', '-c', seed + DIE_RUNNING.format(mark=mark)],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        deadline = time.time() + 40
        while time.time() < deadline and not os.path.exists(mark) and two.poll() is None:
            time.sleep(0.05)
        base.check('process 2 reached its first step', os.path.exists(mark))
        kill9(two)
        running_def = int(re.search(r'DEFINITION (\d+)', two.stdout.read()).group(1))
        dead_boots = {j[2] for j in jobs()}
        base.check(
            'it left its job, its workflow run and its step all `running`',
            [j[:2] for j in jobs()] == [('queued', 0), ('running', 1)]
            and [r[1] for r in runs_of(running_def)] == ['running']
            and rows('SELECT status FROM agentbuilder_noderun') == [('running',)],
            f'{jobs()} {runs_of(running_def)}',
        )
        base.check('the two dead processes had different boot ids', len(dead_boots) == 2)

        print('\n== Boot A: the server, exactly as the app starts it ==')
        server_a, boot_a = boot(api)
        base.check('the server is up and logged its boot id', boot_a is not None, f'{boot_a}')
        deadline = time.time() + 30
        while time.time() < deadline and [j[0] for j in jobs()] != ['done', 'failed']:
            time.sleep(0.1)
        state = jobs()
        base.check(
            'the queued job ran once, as boot A: `done`, one attempt',
            state[0][:3] == ('done', 1, boot_a),
            f'{state}',
        )
        base.check(
            'its workflow ran exactly once and finished',
            [r[1] for r in runs_of(queued_def)] == ['done'],
            f'{runs_of(queued_def)}',
        )
        base.check(
            'the job that was running is `failed` and was not started again',
            state[1][:2] == ('failed', 1) and 'Interrupted by an app restart' in state[1][3],
            f'{state}',
        )
        interrupted = runs_of(running_def)
        base.check(
            'its workflow run is `failed` with the sentence, and there is still one of it',
            [r[1:] for r in interrupted] == [('failed', SENTENCE)],
            f'{interrupted}',
        )
        base.check(
            'nothing says running: no workflow run, no step',
            rows("SELECT COUNT(*) FROM agentbuilder_workflowrun WHERE status = 'running'")
            + rows("SELECT COUNT(*) FROM agentbuilder_noderun WHERE status = 'running'")
            == [(0,), (0,)],
        )
        desk.sign_in(api, py, env)
        # The run panel's own read, on the signed-in session.
        try:
            with api.opener.open(
                f'{origin}/api/agent/workflow/runs/{interrupted[0][0]}/', timeout=20
            ) as resp:
                shown = json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            shown = {'http': exc.code}
        steps = shown.get('node_runs', [])
        base.check(
            'the web API shows that run failed, with the sentence, and its step failed',
            (shown.get('status'), shown.get('error')) == ('failed', SENTENCE)
            and [(n['status'], n['error']) for n in steps] == [('failed', SENTENCE)],
            json.dumps(shown)[:300],
        )

        print('\n== kill -9 the server; boot B ==')
        kill9(server_a)
        server_b, boot_b = boot(api)
        base.check(
            'boot B has a boot id no earlier process had',
            boot_b is not None and boot_b not in dead_boots | {boot_a},
            f'{boot_b}',
        )
        time.sleep(1)  # the pool is idle if the sweep re-drove nothing; give a wrong one time
        base.check(
            'nothing ran again: the same two jobs, one run of each workflow',
            [j[:2] for j in jobs()] == [('done', 1), ('failed', 1)]
            and [r[1] for r in runs_of(queued_def)] == ['done']
            and [r[1] for r in runs_of(running_def)] == ['failed'],
            f'{jobs()} {runs_of(queued_def)} {runs_of(running_def)}',
        )
        kill9(server_b)
    finally:
        for child in children:
            if child.poll() is None:
                try:
                    os.killpg(os.getpgid(child.pid), signal.SIGKILL)
                except ProcessLookupError:
                    pass
        if base.FAIL:
            with open(log_path) as log:
                print('\n--- server.log (tail) ---\n' + log.read()[-3000:])
        shutil.rmtree(tmp, ignore_errors=True)

    print(f'\n{base.PASS} passed, {base.FAIL} failed')
    return 1 if base.FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
