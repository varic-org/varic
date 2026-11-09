"""A REAL Postgres for `test_live_postgres.py` — the one the CI box hands over, or a
throwaway cluster booted here and torn down at exit.

Not a `test_` module: unittest discovery would collect it. Same resolution order as
`infra/scripts/backend_tests.sh`, which is the repo's only other real-Postgres recipe:

  1. POSTGRES_HOST + POSTGRES_PORT in the env (the CI service container; password `pw`).
  2. Otherwise `initdb`/`pg_ctl` from PATH, a homebrew keg or a distro path.
  3. Neither -> RED with an install hint. A gate that skips itself always passes
     (`_browser_harness.require_browser_deps` states the same rule).

`--auth=scram-sha-256` and NOT `--auth=trust`, because one of the things the test proves
is that a wrong password is refused — under trust auth every password is right.

LC_ALL=C on the children only: Postgres 18 on macOS refuses to start ("postmaster became
multithreaded during startup") when the locale is one it must ask the OS to resolve.
"""

import atexit
import glob
import os
import shutil
import socket
import subprocess
import tempfile
import time

USER = 'varic'
PASSWORD = 'pw'
_BIN_GLOBS = (
    '/opt/homebrew/opt/postgresql@*/bin',
    '/usr/local/opt/postgresql@*/bin',
    '/usr/lib/postgresql/*/bin',
)


def _pg_bin():
    initdb = shutil.which('initdb')
    if initdb and shutil.which('pg_ctl'):
        return os.path.dirname(initdb)
    for pattern in _BIN_GLOBS:
        for d in sorted(glob.glob(pattern), reverse=True):
            if os.access(os.path.join(d, 'initdb'), os.X_OK):
                return d
    return None


def _free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


def start():
    """A connection description {host, port, user, password, database} for a live server.
    Raises AssertionError — RED, never a skip — when no server can be had."""
    host, port = os.environ.get('POSTGRES_HOST'), os.environ.get('POSTGRES_PORT')
    if host and port:
        return {
            'host': host,
            'port': port,
            'user': os.environ.get('POSTGRES_USER', USER),
            'password': os.environ.get('POSTGRES_PASSWORD', PASSWORD),
            'database': os.environ.get('POSTGRES_DB', USER),
        }
    pg_bin = _pg_bin()
    if not pg_bin:
        raise AssertionError(
            'integrations postgres harness: no Postgres reachable and no initdb found — start one '
            'and export POSTGRES_HOST/POSTGRES_PORT, or install a server '
            '(macOS: brew install postgresql@14; debian: apt-get install -y postgresql)'
        )
    scratch = tempfile.mkdtemp(prefix='integrations-pg-')
    data = os.path.join(scratch, 'pg')
    pwfile = os.path.join(scratch, 'pw')
    with open(pwfile, 'w') as fh:
        fh.write(PASSWORD + '\n')
    env = {**os.environ, 'LC_ALL': 'C'}
    port = _free_port()

    def stop():
        subprocess.run(
            [os.path.join(pg_bin, 'pg_ctl'), '-D', data, 'stop', '-m', 'immediate'],
            env=env,
            capture_output=True,
        )
        shutil.rmtree(scratch, ignore_errors=True)

    atexit.register(stop)
    init = subprocess.run(
        [
            os.path.join(pg_bin, 'initdb'),
            '-D',
            data,
            '-U',
            USER,
            '--auth=scram-sha-256',
            f'--pwfile={pwfile}',
            '-E',
            'UTF8',
        ],
        env=env,
        capture_output=True,
        text=True,
    )
    if init.returncode != 0:
        raise AssertionError(f'integrations postgres harness: initdb failed\n{init.stderr}')
    started = subprocess.run(
        [
            os.path.join(pg_bin, 'pg_ctl'),
            '-D',
            data,
            '-o',
            f'-p {port} -k /tmp',
            '-l',
            os.path.join(data, 'log'),
            'start',
        ],
        env=env,
        capture_output=True,
        text=True,
    )
    if started.returncode != 0:
        log = (
            open(os.path.join(data, 'log')).read()
            if os.path.exists(os.path.join(data, 'log'))
            else ''
        )
        raise AssertionError(
            f'integrations postgres harness: pg_ctl start failed\n{started.stderr}\n{log}'
        )
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        ready = subprocess.run(
            [os.path.join(pg_bin, 'pg_isready'), '-h', '127.0.0.1', '-p', str(port), '-U', USER],
            env=env,
            capture_output=True,
        )
        if ready.returncode == 0:
            break
        time.sleep(0.2)
    else:
        raise AssertionError('integrations postgres harness: the cluster never answered pg_isready')
    return {
        'host': '127.0.0.1',
        'port': str(port),
        'user': USER,
        'password': PASSWORD,
        'database': 'postgres',
    }
