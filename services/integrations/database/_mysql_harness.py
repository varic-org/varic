"""A REAL MySQL 8 for `test_live_mysql.py` — the one the env names, else the compose one.
A MariaDB is the env's to name: MYSQL_HOST/MYSQL_PORT at it, and the suite asserts MariaDB's
answers where the two differ (R835).

Not a `test_` module: unittest discovery would collect it. Nothing is booted here, unlike
`_pg_harness`: MySQL has no `initdb`, so the server is a container — `docker compose up -d
mysql` (host 127.0.0.1:3307, root, the password the root `.env` sets as MYSQL_ROOT_PASSWORD,
else compose's throwaway default) — or whatever MYSQL_HOST/MYSQL_PORT name.

  1. MYSQL_HOST + MYSQL_PORT in the env (MYSQL_USER, MYSQL_PASSWORD, MYSQL_DATABASE beside).
  2. Otherwise the compose service, its password read from the root .env — read, never
     printed, never logged.
  3. Nothing listening -> RED with the compose hint.

`reachable()` is the one question preflight asks before running the suite: this is the one
live gate allowed to SKIP, saying why, because a laptop without docker would otherwise fail
every preflight (the Postgres gate boots its own cluster from a binary; there is none here).
"""

import os
import socket
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]  # services/integrations/database -> the repo
COMPOSE_HOST = '127.0.0.1'
COMPOSE_PORT = '3307'
COMPOSE_USER = 'root'
COMPOSE_PASSWORD = 'varic_test'  # docker-compose.yml's default; .env's MYSQL_ROOT_PASSWORD wins
COMPOSE_DATABASE = 'varic_test'


def _dotenv():
    """The root .env's KEY=VALUE lines, or nothing."""
    try:
        lines = (_ROOT / '.env').read_text(encoding='utf-8').splitlines()
    except OSError:
        return {}
    found = {}
    for line in lines:
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            key, value = line.split('=', 1)
            found[key.strip()] = value.strip().strip('"').strip("'")
    return found


def describe():
    """A connection description {host, port, user, password, database} — where a live
    server SHOULD be, by the resolution order above."""
    host, port = os.environ.get('MYSQL_HOST'), os.environ.get('MYSQL_PORT')
    if host and port:
        return {
            'host': host,
            'port': port,
            'user': os.environ.get('MYSQL_USER', COMPOSE_USER),
            'password': os.environ.get('MYSQL_PASSWORD')
            or os.environ.get('MYSQL_ROOT_PASSWORD')
            or '',
            'database': os.environ.get('MYSQL_DATABASE', COMPOSE_DATABASE),
        }
    env = _dotenv()
    return {
        'host': COMPOSE_HOST,
        'port': COMPOSE_PORT,
        'user': COMPOSE_USER,
        'password': env.get('MYSQL_ROOT_PASSWORD') or COMPOSE_PASSWORD,
        'database': env.get('MYSQL_DATABASE') or COMPOSE_DATABASE,
    }


def reachable(server=None):
    server = server or describe()
    try:
        with socket.create_connection((server['host'], int(server['port'])), timeout=2):
            return True
    except OSError:
        return False


def start():
    """The description of a live server. Raises AssertionError — RED, never a skip — when
    nothing answers; preflight asks `reachable()` first and skips with the reason."""
    server = describe()
    if not reachable(server):
        raise AssertionError(
            f'integrations mysql harness: nothing answers on {server["host"]}:{server["port"]} '
            '— docker compose up -d mysql, or export MYSQL_HOST/MYSQL_PORT (and MYSQL_PASSWORD) '
            'for a server of your own'
        )
    return server
