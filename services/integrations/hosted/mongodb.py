"""MongoDB, hosted: its official MCP server (`mongodb-mcp-server`), run by Varic per connection.

THREE LOCKS on a Read only connection, strongest first:

  1. THE USER'S OWN PERMISSIONS. Before every spawn (and at save, `check`), `probe.mjs` asks
     the database what the saved user may do; any action outside `READ_ACTIONS` refuses the
     spawn naming the actions — an unknown action fails closed. A server with NO access control
     at all is allowed (owner decision Q-C): `check` says `no_access_control` so the row can
     say so, and locks 2 and 3 are what protect it.
  2. `--readOnly`: the server offers no create/update/delete tool and refuses a top-level
     `$out`/`$merge`.
  3. `vet`: every call's arguments are walked — nested `$facet`, `$lookup.pipeline`,
     `$unionWith.pipeline` included — and a pipeline stage that writes is refused before the
     call leaves Varic. Arguments, never the tool's name. It also covers the surfaces that may
     not write on a Read and write connection (chat, an agent's `source_call`): `aggregate`
     is marked read-only by the server although `$out` writes.

WHAT IS TURNED OFF, FIXED HERE (workflow-invariants, amended 2026-12-16): `connect` and
`disconnect` (they open ANY connection string, past every lock above and the cloud guard),
`export` (writes the host's disk), Atlas Local (drives Docker) and the MongoDB Assistant
(sends questions to mongodb.com). Telemetry is off; logs go to stderr only.

The connection string travels in the child's environment (`MDB_MCP_CONNECTION_STRINGS`,
under the id "preconfigured"), never in argv. On a cloud project it is first rewritten by
`mongodb_uri.prepare` and sent through a `SocksRelay` that judges every host.
"""

import json
import subprocess
import time
from collections import defaultdict

from credentials_core.socks_relay import SocksRelay

from . import mongodb_uri, runtime
from .base import Hosted, HostedRefused, Spec
from .mongodb_uri import UriRefused

DISABLED = 'connect,disconnect,export,atlas-local,assistant'
CONNECTION_ID = 'preconfigured'
PROBE_SECONDS = 20
#: Every check a SPAWN runs (the SRV lookup and lock 1) shares this, so they end — killed on
#: timeout, with their own sentence — well inside the handshake's 20 s (`mcp_sdk.
#: HANDSHAKE_SECONDS`), leaving the server time to start. The probe's own server selection
#: gives up at 8 s.
LAUNCH_CHECK_SECONDS = 12

#: What a Read only user may hold. Anything else — or anything new — refuses.
READ_ACTIONS = frozenset(
    {
        'find', 'listCollections', 'listIndexes', 'listDatabases', 'collStats', 'dbStats',
        'dbHash', 'killCursors', 'changeStream', 'listSearchIndexes', 'planCacheRead',
        'indexStats', 'serverStatus', 'top', 'getLog',
    }
)  # fmt: skip
#: Write stages a pipeline can carry, wherever it is nested.
WRITE_STAGES = ('$out', '$merge')
_FIRST = ('insert', 'update', 'remove')

CAN_WRITE = (
    'This user can change data ({actions} on {where}). Use a read-only user, or untick Read only.'
)
NEEDS_USER = 'MongoDB asks for a sign-in: put a database user in the connection string'
SIGN_IN_REFUSED = 'MongoDB refused the user in the connection string'
UNREACHABLE = 'could not reach MongoDB at {hosts}'
CHECK_FAILED = 'MongoDB could not be checked: {why}'
READ_ONLY_PIPELINE = 'a read-only MongoDB connection cannot run a pipeline that writes ({stage})'
SURFACE_PIPELINE = 'this pipeline writes ({stage}), and this call may only read'
UNREADABLE = 'an unreadable pipeline'


def writes(args) -> str:
    """The first write stage anywhere in `args` ('' for none). A `pipeline` given as a string
    is decoded; one that does not decode is `UNREADABLE`, which refuses like a write."""

    def walk(value, key=''):
        if isinstance(value, str) and key == 'pipeline':
            try:
                value = json.loads(value)
            except ValueError:
                return UNREADABLE
        if isinstance(value, dict):
            for k, v in value.items():
                if k in WRITE_STAGES:
                    return k
                if found := walk(v, k):
                    return found
        elif isinstance(value, list):
            for item in value:
                if found := walk(item, key):
                    return found
        return ''

    return walk(args)


def judge(status, read_only) -> tuple[str, bool]:
    """`(refusal or '', no_access_control)` for `probe.mjs check`'s answer."""
    if not status.get('users'):
        if status.get('listDatabases') != 'ok':
            return NEEDS_USER, False
        return '', True
    if not read_only:
        return '', False
    extra = defaultdict(set)
    for privilege in status.get('privileges') or []:
        for action in privilege.get('actions') or []:
            if action not in READ_ACTIONS:
                extra[action].add(_where(privilege.get('resource') or {}))
    if not extra:
        return '', False
    names = [a for a in _FIRST if a in extra] + sorted(a for a in extra if a not in _FIRST)
    shown = ', '.join(names[:3]) + (f' and {len(names) - 3} more' if len(names) > 3 else '')
    where = sorted(set().union(*(extra[a] for a in names[:3])))
    return CAN_WRITE.format(actions=shown, where=', '.join(where[:3])), False


def _where(resource) -> str:
    if resource.get('cluster'):
        return 'the cluster'
    if resource.get('anyResource'):
        return 'everything'
    return resource.get('db') or 'every database'


class MongoDB(Hosted):
    id = 'mongodb'
    name = 'MongoDB'
    package = 'mongodb-mcp-server'
    entry = 'dist/index.js'
    note = (
        f'Use connectionId "{CONNECTION_ID}" for this connection. Not offered here: connect, '
        'disconnect, export, Atlas Local and the MongoDB Assistant.'
    )

    #: `(host) -> {'srv': [...], 'txt': [...]}`; None asks `probe.mjs srv`. A test's seam.
    resolver = None

    def spawn(self, source, launch) -> Spec:
        read_only = source.get('read_only') is not False
        node, node_env = runtime.node(self)
        root = runtime.package_dir(self)
        uri, _ = self._vetted(
            source['connection_string'], read_only, bool(source.get('private_ok')),
            node, node_env, root, launch.on_close, LAUNCH_CHECK_SECONDS,
        )  # fmt: skip
        # A live run (e2e C4) took the connection's NAME for a database and never recovered.
        launch.note = f'{self.note} {_where_data(uri.path, source.get("name") or "")}'
        args = [*runtime.NODE_OPTIONS, runtime.entry(self, root), '--transport', 'stdio']
        args += ['--disabledTools', DISABLED]
        env = {
            **node_env,
            'MDB_MCP_CONNECTION_STRINGS': json.dumps({CONNECTION_ID: str(uri)}),
            'MDB_MCP_TELEMETRY': 'disabled',
            'DO_NOT_TRACK': '1',
            'MDB_MCP_LOGGERS': 'stderr',
        }
        return Spec(node, tuple([*args, '--readOnly'] if read_only else args), env)

    def check(self, connection_string, read_only, private_ok) -> dict:
        """The save path's check: `{'refusal', 'no_access_control', 'hosts'}`. Raises
        `HostedNotInstalled` when there is nothing to check with yet."""
        node, node_env = runtime.node(self)
        root = runtime.package_dir(self)
        closers = []
        try:
            _, open_ = self._vetted(
                connection_string, read_only, private_ok, node, node_env, root, closers.append
            )
            return {'refusal': '', 'no_access_control': open_, 'hosts': _hosts(connection_string)}
        except HostedRefused as exc:
            return {'refusal': str(exc), 'no_access_control': False, 'hosts': ''}
        finally:
            for close in closers:
                close()

    def vet(self, args, row_read_only, read_only):
        stage = writes(args)
        if not stage:
            return None
        if row_read_only:
            return READ_ONLY_PIPELINE.format(stage=stage)
        return SURFACE_PIPELINE.format(stage=stage) if read_only else None

    def _vetted(self, text, read_only, private_ok, node, node_env, root, on_close, seconds=None):
        """`(uri, no_access_control)` once lock 1 has passed; raises `HostedRefused`. `seconds`
        bounds all its checks together; None gives each `PROBE_SECONDS`."""
        probe = str(runtime.PROBE)
        deadline = None if seconds is None else time.monotonic() + seconds

        def run(mode, value):
            left = PROBE_SECONDS if deadline is None else max(deadline - time.monotonic(), 0.1)
            return _run(node, node_env, root, probe, mode, value, left)

        resolve = self.resolver or (lambda host: run('srv', host))
        try:
            uri = mongodb_uri.prepare(text, private_ok, resolve)
        except UriRefused as exc:
            raise HostedRefused(str(exc)) from None
        relay = None
        if not private_ok:
            relay = SocksRelay()
            on_close(relay.close)
            uri = mongodb_uri.with_proxy(uri, relay)
        try:
            status = run('check', str(uri))
        except HostedRefused as exc:
            if relay is not None and relay.refusals:
                raise HostedRefused(relay.refusals[0]) from None
            raise HostedRefused(_said(exc, uri)) from None
        refusal, open_ = judge(status, read_only)
        if refusal:
            raise HostedRefused(refusal)
        return uri, open_


def _where_data(path, name) -> str:
    """Which database to pass: the one the connection string names, else ask the server."""
    named = f' ("{name}" is this connection\'s name, not a database)' if name else ''
    if path:
        return f'Its data is in database "{path}"{named}.'
    return f'Call list-databases to find its databases{named}.'


def _hosts(text) -> str:
    try:
        return mongodb_uri.hosts_of(text)
    except UriRefused:
        return ''


def _said(exc, uri) -> str:
    """The probe's failure as a sentence, never its raw text when that can be avoided."""
    error = exc.args[1] if len(exc.args) > 1 else {}
    if error.get('code') == 18 or 'Authentication failed' in str(error.get('error')):
        return SIGN_IN_REFUSED
    if error.get('name') == 'MongoServerSelectionError':
        return UNREACHABLE.format(hosts=','.join(uri.hosts))
    return str(exc)


def _run(node, node_env, root, probe, mode, value, seconds=PROBE_SECONDS) -> dict:
    """One `probe.mjs` run; its JSON answer, or `HostedRefused(sentence, error)`."""
    # The same base the server's own launch gets (`stdio_client`): without SystemRoot a
    # Windows process cannot open a socket.
    from mcp.client.stdio import get_default_environment

    env = {**get_default_environment(), **node_env, 'NODE_PATH': str(root / 'node_modules')}
    env['VARIC_SRV_HOST' if mode == 'srv' else 'MDB_URI'] = value
    try:
        done = subprocess.run(
            [node, *runtime.NODE_OPTIONS, probe, mode], env=env, cwd=str(root), capture_output=True, text=True,
            timeout=seconds,
        )  # fmt: skip
    except subprocess.TimeoutExpired:  # `run` has killed it
        raise HostedRefused(CHECK_FAILED.format(why=f'no answer in {seconds:.0f} s')) from None
    try:
        answer = json.loads(done.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        tail = mongodb_uri.redact(done.stderr.strip()[-200:]) or f'exit {done.returncode}'
        raise HostedRefused(CHECK_FAILED.format(why=tail)) from None
    if done.returncode or 'error' in answer:
        why = mongodb_uri.redact(answer.get('error') or f'exit {done.returncode}')[:200]
        if mode == 'srv':
            raise HostedRefused(mongodb_uri.SRV_UNRESOLVED.format(host=value, why=why), answer)
        raise HostedRefused(CHECK_FAILED.format(why=why), answer)
    return answer


HOSTED = MongoDB()
