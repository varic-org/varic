"""gunicorn for the desktop profile:

    DJANGO_SETTINGS_MODULE=config.settings_desktop gunicorn -c config/gunicorn_desktop.py config.wsgi

ONE worker process, on purpose. The background pool (`core/background.py`), the periodic
scheduler (`core/scheduler.py`) and the in-process Slack latch all live in that process; a
second worker would be a second scheduler firing every task twice. Concurrency comes from
the threads, which is what SQLite can use anyway: one writer at a time.

The app is loaded in the worker (no `preload_app`), so `post_worker_init` runs with Django
up and is the one place the boot sweep (`core/boot_sweep.py`), the transaction watch
(`core/txwatch.py`) and the scheduler start.

ONE server per data folder, for the same reason: a second one on another port would be a
second scheduler and a second pool over the same SQLite file. `on_starting` takes an
exclusive lock on `<VARIC_DATA_DIR>/server.lock` and refuses to start without it.

macOS: the worker is a fork of a master that has a second thread (`runner.tether` watches
the app's pipe on one). In such a child the Objective-C runtime aborts the process the first
time a class it has not yet used is touched, and every HTTP client touches one: Python reads
the system proxy settings (`urllib.request.getproxies` -> `_scproxy`) before it dials. So the
first outbound request from a view, a background task or a scheduled task killed the worker.
`_exec_fork_safe` below starts this process again with the runtime's own switch for that
check set, wherever the server was launched from; the switch is read once, at process start,
so it cannot be set from inside. What the check guards against is a class that another
thread was half-way through setting up when the fork happened. The master has no such
thread: the tether's sits in `read(2)` for its whole life, and the master itself makes no
request. Doing the proxy lookup in the master first is NOT a fix (tried: the child then
segfaults some of the time, on the system state the lookup left behind in the parent).
"""

import logging
import os
import signal
import sys
import time

# Before anything is opened. The data folder holds the session table (a session key read
# from the file works as a cookie), stored credentials and job logs: this user's, nobody
# else's. `settings_desktop` sets the same mask for `manage.py`; here it covers the lock
# file, which the master creates before Django is loaded.
os.umask(0o077)

FORK_SAFETY = 'OBJC_DISABLE_INITIALIZE_FORK_SAFETY'


def _exec_fork_safe(platform=sys.platform, environ=os.environ, execve=os.execve):
    """Same interpreter, same arguments, same pid, with the switch set. Once: the second
    time round it is set."""
    if platform != 'darwin' or environ.get(FORK_SAFETY) == 'YES':
        return
    argv = [sys.executable, *sys.orig_argv[1:]]
    execve(sys.executable, argv, {**environ, FORK_SAFETY: 'YES'})


# gunicorn loads its config file under this name. A test that imports the module is not
# a server starting.
if __name__ == '__config__':
    _exec_fork_safe()

bind = f'127.0.0.1:{os.environ["VARIC_PORT"]}'
workers = 1
worker_class = 'gthread'
threads = 16
# The desktop app sends SIGTERM and SIGKILLs five seconds later. Requests in flight get
# two of them: the UI always holds an SSE stream open, so every quit waits this out in full.
graceful_timeout = 2
# No worker timeout. gunicorn's default kills a worker that has not checked in for 30 s, and
# a laptop asleep for longer than that wakes to exactly that: the master replaces the one
# worker, and with it go the scheduler, every chat and workflow in flight and the team passes
# it held in memory (`devtools/team_link.py`). The watchdog buys nothing here: requests run
# on the threads, so a request that hangs never trips it -- only the whole process standing
# still does, which on a desktop is sleep.
timeout = 0

# How long a start waits for a server that is already dead to let go of the folder.
ORPHAN_WAIT_SECONDS = 10

_data_dir_lock = None


def _make_private(data_dir):
    """An install made before the mask above, or by another tool: owner-only from here on.
    Symlinks are left alone (`chmod` would follow one out of the folder)."""
    os.chmod(data_dir, 0o700)
    for here, dirs, names in os.walk(data_dir):
        for name in dirs + names:
            path = os.path.join(here, name)
            mode = os.lstat(path).st_mode
            if not os.path.islink(path) and mode & 0o077:
                os.chmod(path, mode & 0o700)


def _alive(pid):
    try:
        os.kill(int(pid), 0)
    except (ValueError, ProcessLookupError):
        return False
    except PermissionError:
        return True
    return True


def on_starting(server):
    """Refuse to be the second server on this data folder. The lock is an `flock` on a file
    this process keeps open for its whole life; the worker inherits it, and the kernel
    drops it when the last of them is gone, however they went.

    The file's first line is the master's pid, the last its worker's. A master that was
    SIGKILLed leaves its worker holding the lock for the second or so the worker takes to
    notice and leave. That is not a running server, so a start that finds the lock held
    and the master gone waits for it instead of refusing. A live master is refused at once."""
    global _data_dir_lock
    import fcntl  # here, not at the top: `config.serve_windows` reuses this module on Windows

    data_dir = os.environ['VARIC_DATA_DIR']
    os.makedirs(data_dir, mode=0o700, exist_ok=True)
    try:
        _make_private(data_dir)
    except OSError as exc:
        # A volume that has no modes, or a file that is not ours. Said, and the app still
        # starts: what this process creates from here on is private by the mask above.
        sys.stderr.write(f'Could not make {data_dir} private to this user: {exc}\n')
    handle = open(os.path.join(data_dir, 'server.lock'), 'a+')  # noqa: SIM115 -- held open
    deadline = time.monotonic() + ORPHAN_WAIT_SECONDS
    while True:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            handle.seek(0)
            pids = handle.read().split()
        master = pids[0] if pids else 'unknown'
        if _alive(master):
            sys.stderr.write(
                f'Varic is already running on {data_dir} (process {master}). '
                'Quit that one before starting another.\n'
            )
            sys.exit(1)
        if time.monotonic() > deadline:
            sys.stderr.write(
                f'The Varic server that ran on {data_dir} (process {master}) is gone, but '
                f'its worker (process {pids[-1] if pids else "unknown"}) is still holding '
                'the folder. End that process, then start again.\n'
            )
            sys.exit(1)
        time.sleep(0.1)
    handle.truncate(0)
    handle.write(f'{os.getpid()}\n')
    handle.flush()
    _data_dir_lock = handle


#: What `config.settings_desktop` reads once, as the app is loaded in the worker.
SECRET_ENV = ('VARIC_INSTALL_SECRET', 'VARIC_HOST_TOKEN')


def _forget_secrets(environ=os.environ):
    """The settings hold both by now, and nothing reads either from the environment again
    (the master, which starts a new worker, keeps its own copy). Out of this process's
    environment before it starts anything, so no child -- the model's CLI, a `git`, whatever
    is added next -- can be handed the app's host token or the secret every stored
    credential is encrypted under."""
    for name in SECRET_ENV:
        environ.pop(name, None)


def post_worker_init(worker):
    from core import boot_sweep, scheduler, txwatch

    _forget_secrets()
    # Who to name if the master dies and this process outlives it (see `on_starting`).
    _data_dir_lock.write(f'{os.getpid()}\n')
    _data_dir_lock.flush()
    txwatch.start()
    # Before the scheduler and before the first request: nothing else is writing yet, so
    # what the last process left `running` cannot be confused with this one's work. A sweep
    # that fails is logged and the app still starts.
    try:
        boot_sweep.run()
    except Exception:
        logging.getLogger('varic.boot_sweep').exception('boot sweep failed')
    scheduler.start()
    from devtools import agents_hooks, agents_socket

    agents_socket.start()
    agents_hooks.start()
    _end_children_with_the_worker()


def _end_children(now=False):
    """End every process this worker started. The only such process is the model CLI of a
    chat turn in flight (`devtools/subscription_llm.py`); with no child this does nothing.

    `now` (the server was told to stop) sends each SIGTERM at once: the turn is lost
    either way, and its request then ends instead of holding the worker for the whole
    grace period. Whatever is left is handed to a reaper that outlives the worker and
    SIGKILLs it once the worker is gone, however it went (`runner.proctree`)."""
    from runner import proctree

    try:
        if now:
            proctree._send(proctree.tree(os.getpid())[0], signal.SIGTERM)
        proctree.release()
    except Exception:
        logging.getLogger('varic.gunicorn').exception('could not hand over child processes')


def _end_children_with_the_worker():
    """At the signal, not only in `worker_exit`: a request still streaming holds the
    worker for the whole `graceful_timeout`, the master SIGKILLs it at that same moment,
    and a hook that ran only on the way out would lose that race and orphan the CLI."""
    for signum in (signal.SIGTERM, signal.SIGQUIT, signal.SIGINT):
        previous = signal.getsignal(signum)

        def handler(sig, frame, previous=previous):
            _end_children(now=True)
            if callable(previous):
                previous(sig, frame)

        signal.signal(signum, handler)


def worker_exit(server, worker):
    # gunicorn calls this twice for one worker: here in the worker as it leaves, and again
    # in the master when it reaps the child. Only the first is ours.
    if os.getpid() != worker.pid:
        return
    from core import background, scheduler, txwatch

    scheduler.stop()
    txwatch.stop()
    background.shutdown(wait=False)
    # Again here: a turn that started after the signal has a child the first pass missed.
    _end_children()
    # A background task or a request still running sits on a non-daemon pool thread, and the
    # interpreter joins every one of those before it exits: SIGTERM would mean "when the
    # slowest task ends", cut short only by the master's SIGKILL at `graceful_timeout`.
    # Nothing is left to wait for: requests had their grace period before this hook ran,
    # and a task in flight is lost either way.
    #
    # Only on a clean exit. This hook runs in a `finally` with the worker's SystemExit in
    # flight, and its code is how the master tells "failed to boot" (it stops) from "exited"
    # (it starts another): exiting 0 over a boot failure is a respawn loop.
    leaving = sys.exc_info()[1]
    if isinstance(leaving, SystemExit) and not leaving.code:
        logging.shutdown()
        os._exit(0)
