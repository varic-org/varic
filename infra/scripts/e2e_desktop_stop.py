"""Stopping a running ticket, and deleting one mid-run: the stop half of
`e2e_desktop_backend.py`.

The worker is the stub `claude`, told to hold: it starts a child, writes both pids down and
waits, which is a model CLI that would never finish.

  Stop    press Stop -> the ticket says it is stopping -> the runner ends the CLI and its
          child -> the ticket is blocked "Stopped by you", the job `failed`/`stopped` ->
          Reset, Run: it runs to done.
  Delete  delete the ticket mid-run -> the CLI and its child are gone, the run is
          `cancelled` -> restart the server (its boot sweep) and start a runner: nothing
          is running, nothing is claimed.

Also owns the server's start, so the restart is the app's own start and not a second copy.
"""

import os
import sqlite3
import subprocess
import time

import e2e_desktop_scan as scan
import e2e_kit as base

BACKEND = os.path.join(base.REPO_ROOT, 'services', 'backend')

_LIVE_RUNS = "SELECT id FROM devtools_run WHERE status IN ('queued', 'running')"

# Spliced into the stub worker: with E2E_WORKER_HOLD set it never finishes.
STUB_HOLD = (
    'if [ -n "${E2E_WORKER_HOLD:-}" ]; then\n'
    '  echo \'{"type":"assistant","message":{"content":[{"type":"text","text":"holding"}]}}\'\n'
    '  sleep 300 &\n'
    '  echo "$! $$" > "$E2E_WORKER_HOLD"\n'
    '  wait\n'
    'fi\n'
)


def boot(py, env, log):
    """The server, exactly as the app starts it."""
    return subprocess.Popen(
        [
            py,
            '-m',
            'proc_core.tether',
            'gunicorn',
            '-c',
            'config/gunicorn_desktop.py',
            'config.wsgi',
        ],
        cwd=BACKEND,
        env=env,
        stdin=subprocess.PIPE,  # the tether: held open for as long as this script lives
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,  # its own process group: master + worker, nothing else
    )


def wait_up(api, server, within=40) -> bool:
    deadline = time.time() + within
    while time.time() < deadline and server.poll() is None:
        try:
            if api.call('GET', '/csrf/')[0] == 200:
                return True
        except OSError:
            pass
        time.sleep(0.2)
    return False


def _alive(pid) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _until(cond, within) -> bool:
    deadline = time.time() + within
    while time.time() < deadline:
        if cond():
            return True
        time.sleep(0.25)
    return cond()


def _row(api, pid, tid) -> dict:
    s, rows = api.call('GET', f'/tickets/?project_id={pid}&light=true')
    return next((r for r in rows if r['id'] == tid), {}) if s == 200 else {}


def _sql(db, query, *args):
    con = sqlite3.connect(db, timeout=30)
    try:
        return con.execute(query, args).fetchall()
    finally:
        con.close()


def _worktrees(repo) -> int:
    out = subprocess.run(
        ['git', '-C', repo, 'worktree', 'list', '--porcelain'], capture_output=True, text=True
    ).stdout
    return sum(1 for line in out.splitlines() if line.startswith('worktree '))


def _held_ticket(api, pid, start_runner, hold, budget, what):
    """A ticket whose worker is holding: `(ticket id, runner, [child pid, cli pid])`."""
    if os.path.exists(hold):
        os.remove(hold)
    s, ticket = api.call(
        'POST',
        f'/tickets/?project_id={pid}',
        {
            'type': 'feature',
            'prerequisites': [],
            'what_to_do': what,
            'acceptance_criteria': ['it holds'],
            'notes': '',
        },
    )
    tid = ticket['id'] if s == 200 else ''
    s, _ = api.call('POST', f'/tickets/{tid}/run/?project_id={pid}')
    runner = start_runner({'E2E_WORKER_HOLD': hold, 'VARIC_STOP_POLL_S': '1'})
    held = _until(
        lambda: os.path.exists(hold) and _row(api, pid, tid).get('status') == 'in_progress', budget
    )
    pids = [int(p) for p in open(hold).read().split()] if os.path.exists(hold) else []
    base.check(
        f'{tid}: the runner claimed it and its worker is holding (a CLI and its child)',
        held and len(pids) == 2 and all(_alive(p) for p in pids),
        f'run={s} pids={pids}',
    )
    return tid, runner, pids


def journey(api, pid, start_runner, db, tmp, budget, reboot):
    """`reboot()` ends the server and starts it again, returning the new process."""
    hold = os.path.join(tmp, 'worker_hold.txt')

    print('\n== Stop a running ticket ==')
    tid, runner, pids = _held_ticket(api, pid, start_runner, hold, budget, 'hold until stopped')
    s, row = api.call('POST', f'/tickets/{tid}/stop/?project_id={pid}')
    base.check(
        'POST /tickets/{id}/stop/ -> still in progress, and it says it is stopping',
        s == 200 and (row.get('status'), row.get('stop_requested')) == ('in_progress', True),
        f'{s} {row}',
    )
    started = time.monotonic()
    blocked = _until(lambda: _row(api, pid, tid).get('status') == 'blocked', budget)
    row = _row(api, pid, tid)
    base.check(
        'the ticket is blocked "Stopped by you", and no longer stopping',
        blocked
        and (row.get('last_run_note') or '').startswith('⚠ Stopped by you.')
        and row.get('stop_requested') is False,
        f'{row.get("status")} {row.get("last_run_note")!r}',
    )
    print(f'          (blocked {time.monotonic() - started:.1f}s after Stop)')
    base.check(
        'the CLI and the child it started are gone',
        _until(lambda: not any(_alive(p) for p in pids), 10),
        f'{[(p, _alive(p)) for p in pids]}',
    )
    jobs = _sql(db, 'SELECT status, error_kind FROM devtools_runjob WHERE ticket_id = ?', tid)
    live = _sql(db, _LIVE_RUNS)
    base.check(
        'its job is failed/stopped and no run is left queued or running',
        _until(
            lambda: (
                _sql(db, 'SELECT status, error_kind FROM devtools_runjob WHERE ticket_id = ?', tid)
                == [('failed', 'stopped')]
                and not _sql(db, _LIVE_RUNS)
            ),
            10,
        ),
        f'jobs={jobs} live runs={live}',
    )
    scan.stop(runner)
    # Runnable again: Reset (blocked -> ready), Run, and this time the worker finishes.
    s1, _ = api.call(
        'PATCH',
        f'/tickets/{tid}/?project_id={pid}',
        {'current_status': 'blocked', 'new_status': 'ready'},
    )
    s2, _ = api.call('POST', f'/tickets/{tid}/run/?project_id={pid}')
    runner = start_runner({})
    done = _until(lambda: _row(api, pid, tid).get('status') in ('done', 'blocked'), budget)
    final = _row(api, pid, tid)
    # The ticket reads done before the job is reported. A runner ended in between leaves
    # its run `running`, and that run holds the lane the next ticket needs.
    _until(lambda: not _sql(db, _LIVE_RUNS), 15)
    out = scan.stop(runner)
    base.check(
        'Reset, Run: the stopped ticket runs again, to done',
        (s1, s2) == (200, 200) and done and final.get('status') == 'done',
        f'reset={s1} run={s2} {final.get("status")} {final.get("last_run_note")!r}',
    )
    if final.get('status') != 'done':
        print('\n'.join(out.splitlines()[-40:]))

    print('\n== Delete a ticket mid-run ==')
    tid, runner, pids = _held_ticket(api, pid, start_runner, hold, budget, 'hold until deleted')
    s, _ = api.call('DELETE', f'/tickets/{tid}/?project_id={pid}')
    base.check('DELETE /tickets/{id}/ mid-run -> 204', s == 204, f'{s}')
    base.check(
        'the CLI and its child are gone: the runner was told the job no longer exists',
        _until(lambda: not any(_alive(p) for p in pids), budget),
        f'{[(p, _alive(p)) for p in pids]}',
    )
    runs = _sql(db, 'SELECT status, error_kind FROM devtools_run ORDER BY id DESC LIMIT 1')
    base.check(
        'its run is failed/cancelled, and none is queued or running',
        runs == [('failed', 'cancelled')] and not _sql(db, _LIVE_RUNS),
        f'{runs}',
    )
    base.check(
        'the runner finished the cell: its worktree is removed from the folder',
        _until(lambda: _worktrees(os.path.join(tmp, 'repo')) == 1, budget),
        f'{_worktrees(os.path.join(tmp, "repo"))} worktrees',
    )
    scan.stop(runner)
    if os.path.exists(hold):
        os.remove(hold)
    server = reboot()
    runner = start_runner({'E2E_WORKER_HOLD': hold})
    time.sleep(8)  # more than one claim poll (5s)
    scan.stop(runner)
    s, rows = api.call('GET', f'/tickets/?project_id={pid}&light=true')
    base.check(
        'after a server restart a runner claims nothing: no worker started, nothing in progress',
        s == 200
        and not os.path.exists(hold)
        and not [r for r in rows if r['status'] in ('queued', 'in_progress')]
        and not _sql(db, _LIVE_RUNS),
        f'{s} hold={os.path.exists(hold)}',
    )
    return server
