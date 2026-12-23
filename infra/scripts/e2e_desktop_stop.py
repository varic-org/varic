"""The server's start, exactly as the app starts it: `e2e_desktop_backend.py` boots with it."""

import os
import subprocess
import time

import e2e_kit as base

BACKEND = os.path.join(base.REPO_ROOT, 'services', 'backend')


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
