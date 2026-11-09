"""What a desktop-profile stack does differently on Windows: the server, the environment, the
wrapper scripts on PATH, and how a process group is ended."""

import contextlib
import os
import shlex
import shutil
import signal
import subprocess
import sys

WIN = os.name == 'nt'
# The server as the app starts it: gunicorn cannot run on Windows (`config/serve_windows.py`).
SERVER = (
    ['config.serve_windows']
    if WIN
    else ['gunicorn', '-c', 'config/gunicorn_desktop.py', 'config.wsgi']
)
SERVER_MODULE = 'waitress' if WIN else 'gunicorn'


def clean_env(py, home, scratch) -> dict:
    """The environment every child starts from: nothing of the caller's but what the OS needs.
    On Windows, what `apps/desktop/lib/backend/launch.js` WINDOWS_ENV passes on."""
    env = {
        'PATH': os.pathsep.join([os.path.dirname(py), '/usr/local/bin', '/usr/bin', '/bin']),
        'HOME': home,
        'TMPDIR': scratch,
        'LANG': 'en_US.UTF-8',
        'PYTHONDONTWRITEBYTECODE': '1',
        'PYTHONUNBUFFERED': '1',
    }
    if WIN:
        root = os.environ['SYSTEMROOT']
        found = shutil.which('git')
        assert found, 'desktop stack: git is not on PATH (Git for Windows)'
        git = os.path.dirname(found)
        env.update(
            PATH=os.pathsep.join([os.path.dirname(py), git, os.path.join(root, 'System32')]),
            SYSTEMROOT=root,
            WINDIR=root,
            USERPROFILE=home,
            APPDATA=home,
            LOCALAPPDATA=home,
            TEMP=scratch,
            TMP=scratch,
            PATHEXT=os.environ['PATHEXT'],
            COMSPEC=os.environ['COMSPEC'],
            PYTHONUTF8='1',
        )
    return env


def write_cli(binhome, name, py, script, env) -> None:
    """`name` on PATH runs `py script` with `env` set: a .cmd on Windows, a shell script elsewhere."""
    if WIN:
        sets = ''.join(f'@set {k}={v}\n' for k, v in env.items())
        path, text = os.path.join(binhome, name + '.cmd'), f'{sets}@"{py}" "{script}" %*\n'
    else:
        sets = ''.join(f'{k}={shlex.quote(v)} ' for k, v in env.items())
        path = os.path.join(binhome, name)
        text = f'#!/bin/sh\n{sets}exec {shlex.quote(py)} {shlex.quote(script)} "$@"\n'
    with open(path, 'w') as f:
        f.write(text)
    os.chmod(path, 0o755)


def own_group() -> dict:
    """Popen kwargs that put a child and everything it starts in a group of their own."""
    if WIN:
        return {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP}
    return {'start_new_session': True}


def kill_group(pid, sig=signal.SIGTERM) -> None:
    """Signal the group `own_group()` started, and only it. Windows has one signal: the end."""
    if WIN:
        subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'], capture_output=True)
    else:
        os.killpg(pid, sig)


def stop_group(proc, timeout) -> None:
    """End `proc`'s group: TERM, then KILL if it is still there after `timeout` seconds."""
    for sig in (signal.SIGTERM,) if WIN else (signal.SIGTERM, signal.SIGKILL):
        try:
            kill_group(proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            return
        try:
            proc.wait(timeout=timeout)
            return
        except subprocess.TimeoutExpired:
            continue
    print(f'desktop stack: process {proc.pid} outlived its stop', file=sys.stderr)


def rmtree(path) -> None:
    """Best effort, as `ignore_errors`; also clears the read-only bit git sets on its objects,
    which Windows will not delete through."""

    def writable(fn, p, _exc):
        with contextlib.suppress(OSError):  # one locked file must not stop the rest
            os.chmod(p, 0o700)
            fn(p)

    handler = 'onexc' if sys.version_info >= (3, 12) else 'onerror'
    with contextlib.suppress(OSError):
        shutil.rmtree(path, **{handler: writable})
