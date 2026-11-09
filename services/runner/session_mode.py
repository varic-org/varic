"""One runner session: boot checks, the per-project lock, then the poll loop over the
lanes it serves — `tickets` (the job poll), `scan` (rulebook scans) and `merge`
(stream sync/ship). `start` is a session on every lane that never exits on its own; a
box runs one with fewer lanes and an idle window, so the process ends when its work does.

Lifted out of `main.start`; a sibling of main (see `main._seam_module`). Names are
reached as `main.<name>` so every monkeypatch the tests apply to main still lands.
"""

import concurrent.futures
import fcntl
import os
import sys
import time

import requests

main = sys.modules['runner.main']

LANES = frozenset({'tickets', 'scan', 'merge'})

# The server refused the token: it was rotated (a person who could read it left the team) or
# the project is gone. Its own exit code, so whoever started this runner fetches the
# project's current token and starts it again (`host_agent.runner_child`, the desktop app).
TOKEN_REFUSED = 3


#: How long a runner whose credentials were refused waits before asking again.
REFUSED_RETRY_S = 60


def _credentials_at_start(base_url: str, token: str) -> dict:
    """The project's credentials for the clone. Refused in words (HTTP 409): said, then asked
    again until the project is fixed -- never a crash loop, never ambient credentials."""
    while True:
        try:
            return main._fetch_credentials(base_url, {'Authorization': f'Bearer {token}'}) or {}
        except main._creds.Refused as exc:
            print(f'[varic-runner] {exc} Asking again in {REFUSED_RETRY_S}s.', flush=True)
            time.sleep(REFUSED_RETRY_S)


def _boot(token: str, base_url: str):
    """Checks, then the project lock, then the repo. Returns the held lock file."""
    if main._runner_env('DEBUG'):
        print('[varic-runner] debug mode ON', flush=True)
    # No CLI is required by name: a project runs on the runtimes its harness names, so a box
    # or a Mac on its own server has no claude at all. Each is reported here, so a missing
    # one is a startup line rather than an OSError halfway through a ticket (each adapter
    # refuses by name at spawn); with none at all there is nothing this runner can run.
    found = []
    for rid in main._runtime_seam.registered_runtimes():
        rt = main._runtime_seam.get_runtime(rid)
        ok = rt.available() if hasattr(rt, 'available') else True
        found += [rid] if ok else []
        print(
            f'[varic-runner] runtime {rid}: {"available" if ok else "NOT INSTALLED"}'
            f'{"" if ok else " — models on this runtime will fail until it is installed"}',
            flush=True,
        )
    if not found:
        print('Error: no model CLI (claude, codex, pi) is on PATH; nothing can run.')
        sys.exit(1)

    lock_file = _lock(token)

    # INVARIANT: this os.chdir + REPO_ROOT reassignment is process-global and happens
    # ONCE at startup — one project per runner process (the token-keyed lock enforces
    # one instance per project); --max-concurrency>1 is only safe for same-project cells.
    if main.LOCAL_REPO:
        # Local execution mode: operate an existing local clone in place. No fetch,
        # no clone, no creds. Absolute, because `git -C REPO_ROOT` is fragile otherwise.
        local_repo = os.path.abspath(main.LOCAL_REPO)
        if not os.path.isdir(local_repo):
            print(f'[varic-runner] VARIC_LOCAL_REPO does not exist: {main.LOCAL_REPO}', flush=True)
            sys.exit(1)
        # `.git` a DIRECTORY holding a repository. A `.git` FILE is a linked worktree or a
        # submodule, refused on purpose; an empty `.git` folder used to pass, and the scan
        # then read a folder that is no repository. (The backend refuses both when a
        # project is created: `devtools/local_box.py::folder_problem`. Keep them agreeing.)
        if not os.path.isfile(os.path.join(local_repo, '.git', 'HEAD')):
            print(f'[varic-runner] VARIC_LOCAL_REPO is not a git repo: {local_repo}', flush=True)
            sys.exit(1)
        os.chdir(local_repo)
        main.REPO_ROOT = local_repo
        print(
            f'[varic-runner] Operating in local repo (no clone, no fetch): {local_repo}', flush=True
        )
    elif main.PER_PROJECT_REPO == '1':
        creds = _credentials_at_start(base_url, token)
        clone_dir = main._ensure_project_clone(
            creds.get('github_repo', ''),
            creds.get('github_token', ''),
            creds.get('default_branch') or 'main',
        )
        if not clone_dir:
            print(
                '[varic-runner] Could not prepare the per-project repo clone — exiting.', flush=True
            )
            sys.exit(1)
        os.chdir(clone_dir)
        main.REPO_ROOT = clone_dir
        print(f'[varic-runner] Operating in per-project repo: {clone_dir}', flush=True)

    if main.RUN_DB == '1':
        main._ensure_template_db()
    return lock_file


def _lock(token: str):
    """One runner per project: the lock is keyed on the project's token."""
    lock_path = f'/tmp/varic-runner-{token[:16]}.lock'
    lock_file = open(lock_path, 'w')
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print(
            f'Error: another varic-runner is already running for this project '
            f'(lock: {lock_path}). Stop it before starting a new instance.'
        )
        sys.exit(1)
    lock_file.write(str(os.getpid()))
    lock_file.flush()
    return lock_file


def _reap(future, what: str):
    """None once `future` is done, surfacing (not swallowing) anything it raised."""
    if future is None or not future.done():
        return future
    exc = future.exception()
    if exc is not None:
        print(f'[varic-runner] {what} crashed: {exc!r}', flush=True)
    return None


def run_session(
    token: str,
    base_url: str,
    max_concurrency: int = 1,
    lanes: frozenset = LANES,
    idle_exit_s: float | None = None,
) -> int:
    """Serve `lanes` until the token is refused (TOKEN_REFUSED) or, with `idle_exit_s`, until nothing
    has been in flight and every lane has come back empty for that long (0)."""
    lock_file = _boot(token, base_url)

    print(
        f'[varic-runner] Starting. Polling {base_url}{main.NEXT_JOB_PATH} '
        f'every 5s (max-concurrency={max_concurrency}, orchestrator={main.ORCHESTRATOR}, '
        f'command={main.RUN_COMMAND}, lanes={",".join(sorted(lanes))}'
        f'{f", exit-when-idle={idle_exit_s}s" if idle_exit_s is not None else ""}) ...'
    )
    headers = {'Authorization': f'Bearer {token}'}

    # Scans and merge-ops each run on their own executor and cadence, off the
    # run-capacity lane, so they never block the job poll. At most one of each in flight.
    scan_executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    merge_executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    scan_future = merge_future = None
    last_scan_poll = last_merge_poll = 0.0
    quiet: set[str] = set()
    idle_since = time.monotonic()

    with (
        lock_file,
        concurrent.futures.ThreadPoolExecutor(max_workers=max_concurrency) as executor,
    ):
        futures: set[concurrent.futures.Future] = set()
        while True:
            # A claim this pass leaves a future; one that already finished still counts.
            if futures or scan_future or merge_future:
                quiet.clear()
                idle_since = time.monotonic()
            futures = {f for f in futures if _reap(f, 'Run cell')}
            scan_future = _reap(scan_future, 'Scan cell')
            merge_future = _reap(merge_future, 'Merge-op cell')
            if (
                not (futures or scan_future or merge_future)
                and idle_exit_s is not None
                and quiet >= lanes
                and time.monotonic() - idle_since >= idle_exit_s
            ):
                print(f'[varic-runner] Idle for {idle_exit_s}s — session done.', flush=True)
                return 0

            if (
                'scan' in lanes
                and scan_future is None
                and (time.monotonic() - last_scan_poll) >= main.SCAN_POLL_INTERVAL
            ):
                last_scan_poll = time.monotonic()
                scan_future = main._poll_and_dispatch_scan(scan_executor, token, base_url, headers)
                if scan_future is None:
                    quiet.add('scan')

            if (
                'merge' in lanes
                and merge_future is None
                and (time.monotonic() - last_merge_poll) >= main.MERGE_POLL_INTERVAL
            ):
                last_merge_poll = time.monotonic()
                merge_future = main._poll_and_dispatch_merge_op(
                    merge_executor, token, base_url, headers
                )
                if merge_future is None:
                    quiet.add('merge')

            if 'tickets' not in lanes or len(futures) >= max_concurrency:
                time.sleep(1)
                continue

            try:
                response = requests.get(
                    f'{base_url}{main.NEXT_JOB_PATH}',
                    headers=headers,
                    params=main.CAPS_PARAM,
                    timeout=10,
                )
            except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
                print('Server unreachable, retrying in 5s...')
                time.sleep(5)
                continue

            if response.status_code == 204:
                quiet.add('tickets')
                time.sleep(5)
                continue

            if response.status_code == 401:
                print('Invalid token. Check VARIC_RUNNER_TOKEN.')
                return TOKEN_REFUSED

            if response.status_code == 200:
                futures.add(
                    executor.submit(main._run_cell, response.json(), token, base_url, headers)
                )
                continue

            print(
                f'[varic-runner] Unexpected status {response.status_code} from server. Retrying in 5s ...'
            )
            time.sleep(5)
