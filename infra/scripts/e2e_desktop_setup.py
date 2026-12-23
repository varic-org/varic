"""The part of `e2e_desktop_backend.py` that is setup on this computer: the app's box agent
as a real child process (`python -m proc_core.tether host_agent.main run --local`), started
the way the app starts it -- a token minted by `POST /host/local-box/`, an allow-listed
environment -- against the same server, with the stub CLI as its model.

    press Set up -> a question for the person -> the answer -> verified -> the runbook
    Stop mid-command -> stopped inside 2s and the command's process is gone
    kill -9 the agent mid-run, ask for a new token -> the run slot is free at once
    afterwards the folder is byte for byte what it was

Not run on its own: `e2e_desktop_backend.py` boots the server and calls `journey`.
"""

import hashlib
import json
import os
import signal
import sqlite3
import subprocess
import time
import urllib.error
import urllib.request

import e2e_desktop_sse as sse
import e2e_kit as base

STOP_WITHIN_S = 2.0
#: How long the page is polled hard beside a live conversation (`pressure`).
PRESSURE_S = 20


def checksums(root):
    """Every path under `root` outside `.git`: its kind, its mode and its bytes."""
    out = {}
    for here, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not (here == root and d == '.git')]
        for name in dirs + files:
            path = os.path.join(here, name)
            mode = os.lstat(path).st_mode
            if os.path.islink(path):
                out[os.path.relpath(path, root)] = ('link', mode, os.readlink(path))
            elif os.path.isdir(path):
                out[os.path.relpath(path, root)] = ('dir', mode, '')
            else:
                with open(path, 'rb') as fh:
                    out[os.path.relpath(path, root)] = (
                        'file',
                        mode,
                        hashlib.sha256(fh.read()).hexdigest(),
                    )
    return out


def folder_state(repo, git):
    return {
        'files': checksums(repo),
        'status': git('status', '--porcelain'),
        'head': git('rev-parse', 'HEAD'),
        'refs': git('for-each-ref'),
        'worktrees': [
            w
            for w in git('worktree', 'list', '--porcelain').splitlines()
            if w.startswith('worktree ')
        ],
        'registered': sorted(os.listdir(os.path.join(repo, '.git', 'worktrees')))
        if os.path.isdir(os.path.join(repo, '.git', 'worktrees'))
        else [],
    }


def descendants(root):
    rows = [
        tuple(int(v) for v in line.split()[:2]) + (line.split(None, 2)[2],)
        for line in subprocess.run(
            ['/bin/ps', '-A', '-o', 'pid=,ppid=,command='], capture_output=True, text=True
        ).stdout.splitlines()
        if len(line.split(None, 2)) == 3
    ]
    kids, found, stack = {}, [], [root]
    for pid, ppid, _cmd in rows:
        kids.setdefault(ppid, []).append(pid)
    while stack:
        for pid in kids.get(stack.pop(), ()):
            found.append(pid)
            stack.append(pid)
    names = {pid: cmd for pid, _ppid, cmd in rows}
    return {pid: names.get(pid, '') for pid in found}


def sleepers(agent):
    """The `sleep 600` the stub's setup started, under the agent (and what wraps it)."""
    return sorted(
        p for p, cmd in descendants(agent.pid).items() if cmd.rstrip().endswith('sleep 600')
    )


class Agent:
    def __init__(self, py, origin, clean, binhome, root, log_path, kinds='setup'):
        self.py, self.origin, self.clean, self.binhome = py, origin, clean, binhome
        self.root, self.log_path, self.proc, self.kinds = root, log_path, None, kinds
        os.makedirs(root, exist_ok=True)

    def start(self, token):
        """The contract's allow-list, and nothing else: the BOX token is the only secret."""
        env = {
            **{k: self.clean[k] for k in ('HOME', 'TMPDIR', 'LANG', 'PYTHONUNBUFFERED')},
            'PATH': self.binhome + os.pathsep + self.clean['PATH'],
            'PYTHONPATH': os.path.join(base.REPO_ROOT, 'services'),
            'VARIC_URL': self.origin,
            'VARIC_HOST_TOKEN': token,
            'VARIC_HOST_WORK_KINDS': self.kinds,
            'VARIC_WORKSPACE_ROOT': self.root,
            # A journey's fake vendor (a Gemini setup runs on Varic's own loop, over HTTP).
            **{k: self.clean[k] for k in ('VARIC_GOOGLE_BASE_URL',) if k in self.clean},
        }
        self.proc = subprocess.Popen(
            [self.py, '-m', 'proc_core.tether', 'host_agent.main', 'run', '--local'],
            cwd=self.root,
            env=env,
            stdin=subprocess.PIPE,
            stdout=open(self.log_path, 'a'),  # noqa: SIM115 -- the child's for its life
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        return self.proc

    def end(self, sig=signal.SIGTERM, wait=8):
        if self.proc is None or self.proc.poll() is not None:
            return
        try:
            os.killpg(self.proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            self.proc.wait(timeout=wait)
        except subprocess.TimeoutExpired:
            os.killpg(self.proc.pid, signal.SIGKILL)
            self.proc.wait(timeout=5)


def mint(origin, host_token):
    """What the app asks before it starts its box agent."""
    req = urllib.request.Request(
        origin + '/api/devtools/host/local-box/',
        data=b'{}',
        headers={'X-Varic-Host-Token': host_token, 'Content-Type': 'application/json'},
        method='POST',
    )
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            req, timeout=20
        ) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode('utf-8', 'replace')[:200]


def hermetic(py) -> bool:
    """Whether the agent's model will be the stub. The Agent SDK prefers a CLI bundled in
    its own wheel over PATH; an agent that does not name its CLI would run that real one."""
    probe = (
        'import claude_agent_sdk, os, sys; sys.exit(0 if os.path.exists(os.path.join('
        "os.path.dirname(claude_agent_sdk.__file__), '_bundled', 'claude')) else 1)"
    )
    bundled = subprocess.run([py, '-c', probe], capture_output=True).returncode == 0
    # `setup_model.py`: the one place a box and this computer both build the credential.
    with open(os.path.join(base.REPO_ROOT, 'services', 'host_agent', 'setup_model.py')) as fh:
        names_its_cli = 'cli_path' in fh.read()
    return names_its_cli or not bundled


def pressure(log_path, db_path, seconds):
    """The setup follower polls twice a second while the agent posts about once a second,
    beside the runner's heartbeats: what that cost the one writer SQLite has."""
    with open(log_path) as fh:
        log = fh.read()
    busy, held = log.count('503 busy'), log.count('varic.txwatch')
    locked = log.count('database is locked')
    con = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True, timeout=10)
    try:
        posts = con.execute('select coalesce(sum(frame_seq), 0) from devtools_hostwork').fetchone()[
            0
        ]
    finally:
        con.close()
    base.check(
        'no request was refused as busy and no transaction was held long',
        busy == 0 and held == 0,
        f'503={busy} txwatch={held}',
    )
    print(
        f'        (writer pressure over {seconds:.0f}s of chat + setup: {posts} agent posts, '
        f'503 busy={busy}, "database is locked"={locked}, txwatch warnings={held})'
    )


def capture(api, pid, body=None):
    return sse.Stream(api, f'/setup/capture/?project_id={pid}', body or {}, timeout=90)


def stop(api, pid):
    """The Stop button, and wait for the run to have ended."""
    frames = capture(api, pid, {'stop': True}).rest()
    sse.wait_for(lambda: not status(api, pid).get('running'), 15, 0.2)
    return frames


def status(api, pid):
    return api.call('GET', f'/setup/status/?project_id={pid}')[1] or {}


def journey(api, agent, pid, other_pid, repo, git, origin, host_token, db_path):
    print('\n== Setup on this computer (real box-agent child, stub CLI) ==')
    if not hermetic(agent.py):
        base.check(
            "the box agent would run the SDK's bundled claude, not the stub: host_agent must "
            'name its CLI (SubscriptionToken(cli_path=...)) before this can run here',
            False,
        )
        return
    before = folder_state(repo, git)
    s, rows = mint(origin, host_token)
    ok = s == 200 and len(rows) == 1 and set(rows[0]) == {'box_id', 'token'}
    base.check('POST /host/local-box/ -> one row, {box_id, token}', ok, f'{s} {str(rows)[:120]}')
    if not ok:
        return
    box_token = rows[0]['token']
    s, _ = api.call('GET', '/host/next-work/?kinds=setup', bearer=box_token)
    base.check('the minted token opens the box routes', s == 204, f'{s}')
    s, listed = api.call('GET', '/workers/')
    base.check(
        'no list of servers shows this computer',
        s in (200, 403) and not (s == 200 and listed),
        f'{s} {listed}',
    )
    agent.start(box_token)

    # --- press Set up: a question, an answer, verified --------------------------------
    run, branch = sse.press_setup(api, pid)
    base.check(
        'the first press asks to confirm the checked-out branch, and yes starts the run',
        bool(branch) and '`feature/wip`' in branch['question'] and run.status == 200,
        f'{branch} {run.status} {run.detail}',
    )
    ask = run.until(lambda f: f.get('event') == 'needs_you', 60)
    base.check(
        'capture streams, and reaches a question for the person',
        bool(ask),
        f'{run.status} {run.detail} {run.frames[-3:]}',
    )
    if not ask:
        print(open(agent.log_path).read()[-3000:])
        return
    print(f'        (asked: {str(ask.get("ask", {}).get("question") or ask.get("ask"))[:110]})')
    live = status(api, pid)
    base.check(
        'status while it waits: this machine, not a sandbox, no replay',
        (live.get('supported'), live.get('sandboxed'), live.get('where'), live.get('replayable'), live.get('runbook_path'))
        == (True, False, {'where': 'this machine'}, False, ''),
        f'{ {k: live.get(k) for k in ("supported", "sandboxed", "where", "replayable", "runbook_path")} }',
    )  # fmt: skip
    s, said = api.call(
        'POST',
        f'/setup/capture/?project_id={pid}',
        {'answer': {'id': ask['ask']['id'], 'value': 'no'}},
    )
    base.check(
        'the answer -> 202, handed to the live run',
        s == 202 and said == {'delivered': True},
        f'{s} {said}',
    )
    done = run.until(lambda f: f.get('event') == 'done' or f.get('kind') in ('done', 'error'), 60)
    verified = bool(done) and bool((done.get('frame') or done).get('verified'))
    base.check('the run ends verified', verified, f'{done}')
    kept = sse.wait_for(
        lambda: (status(api, pid).get('runbook') or '') and status(api, pid), 15, 0.3
    )
    base.check(
        'status then carries the runbook',
        bool(kept) and '# How to run' in kept['runbook'],
        f'{str(kept)[:200]}',
    )
    s, refused = api.call('POST', f'/setup/run/?project_id={pid}')
    base.check(
        'replay is refused in a sentence about this computer',
        s == 400 and 'this computer' in str(refused),
        f'{s} {refused}',
    )
    s, other = api.call('GET', f'/host/work/{10**6}/credential/', bearer=box_token)
    base.check('the agent is given nothing for a unit it does not hold', s == 409, f'{s}')
    # The resting conversation posts every second and this stream's follower reads the unit
    # twice a second: the page's own polls on top of that, for a while, and none is refused.
    polls, refused, began = 0, [], time.monotonic()
    while time.monotonic() - began < PRESSURE_S:
        for path in (
            f'/setup/status/?project_id={pid}',
            f'/projects/{pid}/readiness/',
            f'/projects/{pid}/credentials/',
        ):
            code = api.call('GET', path)[0]
            polls += 1
            if code != 200:
                refused.append(code)
        time.sleep(0.1)
    base.check(
        f'{polls} page polls beside a live setup over {PRESSURE_S}s: none refused',
        not refused,
        f'{refused[:10]}',
    )
    run.close()
    stop(api, pid)

    # --- Stop mid-command --------------------------------------------------------------
    run = capture(api, pid, {'say': 'STUB-STOP run something long'})
    running = sse.wait_for(lambda: sleepers(agent.proc), 40)
    base.check(
        'a long command is running under the agent',
        bool(running),
        f'{run.status} {run.detail} {run.frames[-3:]}',
    )
    pressed = time.monotonic()
    capture(api, pid, {'stop': True}).rest()
    ended = run.until(lambda f: f.get('kind') in ('done', 'error'), 20)
    took = round(time.monotonic() - pressed, 2)
    waits = [sse.gone_within(p, 3) for p in running or []]
    left = None if not waits or None in waits else max(waits)
    base.check(
        f'Stop -> stopped inside {STOP_WITHIN_S:.0f}s, and the command is gone',
        bool(ended) and ended.get('stopped') is True and took < STOP_WITHIN_S and left is not None,
        f'{ended} took {took}s command gone={left}',
    )
    print(f'        (stopped {took}s after the press; the command gone {left}s after that)')
    run.close()
    sse.wait_for(lambda: not status(api, pid).get('running'), 15, 0.2)

    # --- kill -9 the agent mid-run; the app asks for a new token ------------------------
    run = capture(api, pid, {'say': 'STUB-STOP again'})
    orphans = sse.wait_for(lambda: sleepers(agent.proc), 40)
    base.check('a run is working when its agent is killed', bool(orphans), f'{run.frames[-3:]}')
    agent.end(signal.SIGKILL)
    base.check(
        'the run is still marked running the moment its agent is killed',
        status(api, pid).get('running') is True,
    )
    asked = time.monotonic()
    s, rows = mint(origin, host_token)
    free = status(api, pid)
    base.check(
        'a new token for the box: the old run is over and the slot is free at once',
        s == 200 and free.get('running') is False and time.monotonic() - asked < 2,
        f'{s} running={free.get("running")} {round(time.monotonic() - asked, 2)}s',
    )
    s, _ = api.call('GET', '/host/next-work/?kinds=setup', bearer=box_token)
    base.check("the killed agent's token opens nothing any more", s == 401, f'{s}')
    run.close()
    for orphan in orphans or []:
        # SIGKILL runs none of the agent's cleanup, so its command outlives it. Not this
        # script's to assert -- only to clean up after itself.
        if sse.alive(orphan):
            os.kill(orphan, signal.SIGKILL)
    agent.start(rows[0]['token'])
    again = capture(api, pid, {'say': 'STUB-ASKED once more'})
    redo = again.until(lambda f: f.get('event') == 'done' or f.get('kind') in ('done', 'error'), 60)
    base.check(
        'the restarted agent takes the next run to verified',
        bool(redo) and bool((redo.get('frame') or redo).get('verified')),
        f'{redo}',
    )
    again.close()
    stop(api, pid)

    # --- the agent is this computer's and nothing more ---------------------------------
    con = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True, timeout=10)
    try:
        runs_on = con.execute('select runs_on from devtools_workspace').fetchall()
        boxes = con.execute(
            'select this_computer, work_kinds, token_prefix from devtools_workerhost'
        ).fetchall()
        default = con.execute(
            'select count(*) from devtools_workspace where default_box_id is not null'
        ).fetchone()[0]
        units = con.execute(
            'select kind, project_id, count(*), sum(frame_seq) from devtools_hostwork group by 1, 2'
        ).fetchall()
        secrets_kept = con.execute(
            "select count(*) from devtools_hostwork where params like '%sk-ant-%' or result like '%sk-ant-%' or frames like '%sk-ant-%'"
        ).fetchone()[0]
    finally:
        con.close()
    base.check(
        'after all that checking in: still on the fleet, no default box, setup, agents and scans',
        set(runs_on) == {('fleet',)}
        and default == 0
        and boxes == [(1, '["setup", "agents", "rulebook_scan"]', '')],
        f'{runs_on} default={default} {boxes}',
    )
    base.check(
        'the only setup it was ever given is for the project that asked',
        [project for kind, project, _n, _s in units if kind == 'setup'] == [pid]
        and other_pid != pid,
        f'{units}',
    )
    base.check('no credential was kept on any unit', secrets_kept == 0, f'{secrets_kept}')
    agent.end()
    left = descendants(os.getpid())
    base.check(
        'SIGTERM: the agent and everything it started are gone',
        agent.proc.poll() is not None
        and not [c for c in left.values() if 'host_agent' in c or c.strip() == 'sleep 600'],
        f'{left}',
    )

    after = folder_state(repo, git)
    differing = sorted(
        k
        for k in set(before['files']) | set(after['files'])
        if before['files'].get(k) != after['files'].get(k)
    )
    base.check(
        'the folder is byte for byte what it was',
        not differing and not [p for p in after['files'] if p.startswith('.varic')],
        f'{differing}',
    )
    base.check(
        'same HEAD, same refs, same uncommitted work, one worktree, nothing registered',
        all(before[k] == after[k] for k in ('status', 'head', 'refs'))
        and len(after['worktrees']) == 1
        and after['registered'] == [],
        f'{ {k: after[k] for k in ("status", "worktrees", "registered")} }',
    )
    print(f'        ({len(after["files"])} paths compared; box units and their H4 posts: {units})')


def chat_and_setup(chat, py, api, pid, repo, git, token, tmp, clean, binhome, vendor_port, env):
    """Step 5a of the journey: both halves need the Agent SDK in the server's python."""
    has_sdk = subprocess.run([py, '-c', 'import claude_agent_sdk'], capture_output=True)
    base.check(
        'this python has claude-agent-sdk (services/backend/requirements-desktop.txt)',
        has_sdk.returncode == 0,
    )
    if has_sdk.returncode != 0:
        return None
    began = time.monotonic()
    stub_dir, db_path = (
        os.path.join(tmp, 'stub'),
        os.path.join(env['VARIC_DATA_DIR'], 'varic.sqlite3'),
    )
    origin = f'http://127.0.0.1:{env["VARIC_PORT"]}'
    keyed = chat.journey(api, pid, repo, token, stub_dir, vendor_port, clean['HOME'])
    agent = Agent(
        py, origin, clean, binhome, os.path.join(tmp, 'box'), os.path.join(tmp, 'agent.log')
    )
    failed_before = base.FAIL
    try:
        journey(api, agent, pid, keyed, repo, git, origin, env['VARIC_HOST_TOKEN'], db_path)
    finally:
        agent.end(signal.SIGKILL, wait=2)
    pressure(os.path.join(tmp, 'server.log'), db_path, time.monotonic() - began)
    if base.FAIL > failed_before and os.path.exists(agent.log_path):
        print('---- box agent log (last 40 lines) ----')
        with open(agent.log_path) as fh:
            print(''.join(fh.readlines()[-40:]))
    return keyed
