"""varic's OWN stdio MCP server — the channel a vendor CLI can be given (Phase 2b).

THE PROBLEM. `codex` is a vendor CLI run as a SUBPROCESS driving its own
tool loop, so varic cannot hand it an in-process tool server the way the Claude SDK path
gets one (`harnesses/claude/toolset.py`) or the way the owned loops put specs in a round.
It CAN mount an MCP server over stdio. So varic runs one of its own, speaking the same
three catalog tools (`catalog.py`) every other dialect offers.

HOW IT REACHES THE TURN'S RUNTIME, and why that way. Two designs were available: a child
that DIALS THE SOURCES ITSELF from a handle varic passes, or a thin pipe back to the parent's
runtime. THE PIPE IS CHOSEN, for two reasons that are the same reason:

  1. CREDENTIALS. A child that dialled its own sessions would need every connection's token,
     and the only way to give it one is the argv or the environment of a process the CLI
     itself spawns — i.e. inside the CLI's own config. That is precisely what the proxy
     exists to prevent. Here the whole of what the CLI is told is a socket path.
  2. ONE RUNTIME PER TURN. The budget, the three ceilings, the read-only withholding and the
     honesty account (`facts.account`) all live on ONE `SourcesRuntime`. A second runtime in
     a child would have its own 60-call cap and its own call log, and the account the person
     reads would be about a different object from the one the model was briefed on.

So `ProxyHost` stays in the orchestrator process holding the runtime, and the child is a
dumb translator: MCP JSON-RPC on stdin/stdout, newline-delimited JSON over a unix socket to
the parent, which runs `catalog.run(runtime, name, args)` and answers.

THE SOCKET IS NOT A SECRET AND CARRIES NO TOKEN. Its access control is the filesystem: a
0700 directory the turn creates and deletes, with a 0600 socket inside it. There is no
bearer token on the command line and none in the child's environment, which is the honest
version of "nothing about a connection's credentials reaches the CLI".

RUN AS A SCRIPT, NOT AS A MODULE. The CLI spawns `python3 <this file> <socket>`, and the
child half below imports nothing from this package — the jailed child env carries no
PYTHONPATH, and a relative import would need one. The parent half's `catalog` import is
therefore INSIDE its functions, so importing this file as a script cannot fail on it.
"""

import json
import os
import shutil
import socket
import stat
import sys
import tempfile
import threading

#: The MCP server name the CLI mounts us under. The same name the Claude path uses for its
#: in-process sources server, because it is the same offer through a different door.
SERVER_NAME = 'orch_sources'

#: What `initialize` answers when the client named no version of its own. The three tools
#: are `tools/list` + `tools/call`, which have not changed shape across revisions, so the
#: client's own version is echoed back when it sent one.
PROTOCOL_VERSION = '2025-06-18'

#: The parent<->child wire: one JSON object per line, two ops.
_OP_TOOLS = 'tools'
_OP_CALL = 'call'

#: How often the accept loop looks up to see whether the turn is over.
_ACCEPT_POLL_S = 0.5

_GONE = 'this turn has ended — its connected sources are no longer reachable'


def owns_its_tools(runtime) -> bool:
    """True for a runtime that IS the turn's whole tool surface and says so: setup's shell.

    Three things follow from that one statement, and all three are needed together, which is
    why it is one attribute and not three flags. It is served WHOLE through this proxy (its
    own `tools()`, its own `call`, its own `withdrawn`), never through the chat catalog. The
    CLI carrying it has its OWN shell and file tools switched off, because a command the CLI
    ran itself would pass no classifier, no permission card and no OS sandbox. And its calls
    may take as long as a build takes, or as long as a person takes to answer a card.

    A workflow step's runtime does not say this and is still refused by `mount`: that
    invariant is about a workflow step being offered its servers one tool per tool, and it
    is untouched. The default is False -- the attribute must BE True."""
    return getattr(runtime, 'owns_its_tools', False) is True


def _mcp(specs) -> list:
    return [
        {
            'name': spec['name'],
            'description': spec['description'],
            'inputSchema': spec['input_schema'],
        }
        for spec in specs
    ]


def tool_listing(runtime, database=None, outputs=None):
    """What this proxy serves, in MCP's spelling — `inputSchema`, not `input_schema`.

    The three catalog tools when the turn has sources, plus `query_database` when it has a
    connected database, plus `write_output` when it can hand a file back. THE LAST TWO ARE
    HERE AND NOT IN THE CATALOG on purpose: on every other dialect they are CODE tools,
    sitting beside `read_file` in the turn's own allowlist, because varic owns the driver,
    the read-only transaction and the attachments store — neither is dialled over MCP. A
    vendor CLI has no channel for an in-process Python tool, and this socket is the one
    channel it does have, so varic's own tools travel it together.

    Public because this is the ONE mounting site that re-spells the specs for another
    protocol, and so the one that can drift from the other sites on its own
    (`test_chat_catalog_parity` reads it).
    """
    from . import catalog

    if owns_its_tools(runtime):
        return _mcp(runtime.tools())
    specs = list(catalog.catalog_tools(runtime)) if runtime is not None else []
    if database is not None and database.spec() is not None:
        specs.append(database.spec())
    if outputs is not None:
        specs.append(outputs.spec())
    return _mcp(specs)


def bare_tool(name):
    """The CATALOG name a vendor CLI just reported calling, or `name` unchanged.

    A CLI names an MCP tool in its own spelling — `orch_sources__source_call`,
    `orch_sources.source_call`, `orch_sources_source_call` — and the chat layer's status
    renderer switches on the bare name (`chat_turn._tool_status_text`), so without this a
    person watching a codex turn reads "Using orch_sources__source_call..." where a Claude
    turn reads "Asking logs...". The two dialects would disagree about the same event.

    MEMBERSHIP, NOT PARSING: the remainder after this server's own prefix must BE one of the
    names this proxy serves, or nothing is stripped. Nothing here guesses at a separator's
    meaning or at a tool's purpose — the same rule `runtime.py` holds about wire names.
    """
    from integrations.database import chat_tool

    from .. import outputs as chat_out
    from . import catalog

    text = str(name or '')
    if not text.startswith(SERVER_NAME):
        return text
    rest = text[len(SERVER_NAME) :].lstrip('_.:/-')
    return rest if rest in (*catalog.NAMES, chat_tool.NAME, chat_out.NAME) else text


def mount(sources, database=None, outputs=None):
    """The `ProxyHost` for one turn, or a TypeError naming the parameter.

    A WORKFLOW STEP IS REFUSED HERE, on purpose. This channel serves the CATALOG, and the
    invariant's amendment gave the catalog to chat alone — a workflow step is still offered
    each server whole, one tool per tool. So a runtime that does not say it is a read-only
    chat one is not something this door can speak for, and `workflow_llm`'s existing
    `except TypeError` refusal keeps its wording byte for byte rather than this file
    quietly changing what a workflow step is offered.

    `sources` MAY BE None WHEN `database` OR `outputs` IS NOT. A project whose only
    connection is a database has nothing to dial and everything to query, and every chat
    turn can write a file whatever it has connected — refusing the mount there would be the
    silent withdrawal Phase 2c deleted: the CLI would simply never see the tool.
    """
    from . import catalog

    if owns_its_tools(sources):
        return ProxyHost(sources, database, outputs)
    if sources is not None and not catalog.offers_catalog(sources):
        raise TypeError(
            'sources: this runner mounts varic’s stdio catalog proxy, which serves a '
            'read-only chat runtime. A workflow step is offered its servers whole and '
            'cannot be served here.'
        )
    return ProxyHost(sources, database, outputs)


#: The longest path `bind` takes for an AF_UNIX socket: 104 bytes on macOS (108 on Linux),
#: the terminating NUL included.
_SUN_PATH_MAX = 104
_SOCKET_NAME = 'proxy.sock'


def _socket_dir() -> str:
    """A fresh 0700 directory for the socket: under TMPDIR, or under /tmp when TMPDIR is so
    long the socket path would not fit (`AF_UNIX path too long`, a macOS sandbox TMPDIR)."""
    path = tempfile.mkdtemp(prefix='varic-sources-')
    if len(os.path.join(path, _SOCKET_NAME).encode()) < _SUN_PATH_MAX:
        return path
    os.rmdir(path)
    return tempfile.mkdtemp(prefix='varic-', dir='/tmp')


class ProxyHost:
    """The parent half: a unix socket in a 0700 directory, answering off ONE runtime.

    Started when a sourced turn spawns its CLI and closed in that turn's `finally`, so the
    socket and its directory live exactly as long as the turn does.
    """

    def __init__(self, runtime, database=None, outputs=None):
        self._runtime = runtime
        self._database = database
        self._outputs = outputs
        self._dir = _socket_dir()
        os.chmod(self._dir, stat.S_IRWXU)
        self.socket_path = os.path.join(self._dir, _SOCKET_NAME)
        self._server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._server.bind(self.socket_path)
        os.chmod(self.socket_path, stat.S_IRUSR | stat.S_IWUSR)
        self._server.listen(8)
        # A TIMED accept, not a blocking one: closing a listening socket that another
        # thread is parked in `accept()` on is not portably a wake-up, and a turn that
        # leaked one parked thread per send would leak one per send forever.
        self._server.settimeout(_ACCEPT_POLL_S)
        self._lock = threading.Lock()
        self._open = []
        self._closed = False
        threading.Thread(target=self._accept, daemon=True).start()

    @property
    def command(self):
        """What the CLI is told to spawn. A path on disk, and nothing else."""
        return [sys.executable, os.path.abspath(__file__), self.socket_path]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        """Idempotent, and it takes the socket with it — a call arriving after this reads
        as a closed connection in the child, which answers the model an error rather than
        blocking on a runtime that is gone."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            conns, self._open = self._open, []
        for conn in conns:
            # SHUTDOWN BEFORE CLOSE, and that order is the whole of this teardown working.
            # `makefile` takes an io reference, so `close()` on a socket with a live file
            # wrapper defers the real close — the child's `readline` went on blocking and a
            # call made after the turn ended hung instead of answering. `shutdown` ends the
            # connection at the kernel, so the child reads EOF and tells the model so.
            _quietly(lambda c=conn: c.shutdown(socket.SHUT_RDWR))
            _quietly(conn.close)
        _quietly(self._server.close)
        shutil.rmtree(self._dir, ignore_errors=True)

    def _accept(self):
        while True:
            if self._closed:
                return
            try:
                conn, _ = self._server.accept()
            except TimeoutError:
                continue
            except OSError:
                return  # closed with the turn
            with self._lock:
                if self._closed:
                    _quietly(conn.close)
                    return
                self._open.append(conn)
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn):
        """One connection, until it closes. NOTHING MAY ESCAPE THIS THREAD: it has no
        caller, so an exception would reach threading's default excepthook and print an
        unscrubbed traceback on stderr — the same rule `chat_run`'s worker holds."""
        try:
            with conn.makefile('rw', encoding='utf-8', newline='\n') as pipe:
                for line in pipe:
                    try:
                        request = json.loads(line)
                    except ValueError:
                        return
                    pipe.write(json.dumps(self._answer(request)) + '\n')
                    pipe.flush()
        except OSError:
            return  # the turn ended under us, or the child went away
        except Exception:  # noqa: BLE001 — a daemon thread's last line of defence
            return

    def _answer(self, request):
        op = request.get('op')
        if op == _OP_TOOLS:
            return {'tools': tool_listing(self._runtime, self._database, self._outputs)}
        if op == _OP_CALL:
            text, is_error = self._call(str(request.get('name') or ''), request.get('args'))
            return {'text': text, 'is_error': bool(is_error)}
        return {'text': f'{op} is not an operation of this proxy', 'is_error': True}

    def _call(self, name, args):
        """Dispatch by MEMBERSHIP of what this proxy serves — the database tool to the
        turn's `Databases`, the file tool to its `Outputs`, everything else to the one
        catalog door. Both are the same
        objects the Claude path and the two owned loops call, so a CLI turn's caps, call log
        and account are the turn's own and not a second set."""
        if owns_its_tools(self._runtime):
            # Its own door, with its own refusal first: a tool it has withdrawn (a cap, a
            # Stop) answers with the reason instead of running.
            refused = self._runtime.withdrawn(name)
            if refused:
                return refused, True
            return self._runtime.call(name, args if isinstance(args, dict) else {})
        from integrations.database import chat_tool

        from .. import outputs as chat_out
        from . import catalog

        if name == chat_tool.NAME and self._database is not None and self._database.any():
            return self._database.run(args if isinstance(args, dict) else {})
        if name == chat_out.NAME and self._outputs is not None:
            return self._outputs.run(args if isinstance(args, dict) else {})
        if self._runtime is None or name not in catalog.NAMES:
            served = [t['name'] for t in tool_listing(self._runtime, self._database, self._outputs)]
            return f'{name} is not a tool this turn has. These are: {", ".join(served)}.', True
        return catalog.run(self._runtime, name, args)


def _quietly(fn):
    try:
        fn()
    except OSError:
        pass


# ── the CHILD: MCP JSON-RPC on stdio, this package unimportable ───────────────


class _Link:
    """The child's end of the pipe. Connects on first use so the handshake still answers
    when the parent is already gone — a dead proxy must be a readable error, not silence."""

    def __init__(self, path):
        self._path = path
        self._pipe = None

    def ask(self, payload):
        try:
            if self._pipe is None:
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                sock.connect(self._path)
                self._pipe = sock.makefile('rw', encoding='utf-8', newline='\n')
            self._pipe.write(json.dumps(payload) + '\n')
            self._pipe.flush()
            line = self._pipe.readline()
        except OSError:
            return None
        return json.loads(line) if line else None


def _result(link, request):
    """The JSON-RPC `result` for one request, or `(None, code, message)` for an error."""
    method = request.get('method')
    params = request.get('params') or {}
    if method == 'initialize':
        return (
            {
                'protocolVersion': params.get('protocolVersion') or PROTOCOL_VERSION,
                'capabilities': {'tools': {}},
                'serverInfo': {'name': SERVER_NAME, 'version': '1'},
            },
            None,
            '',
        )
    if method == 'ping':
        return {}, None, ''
    if method == 'tools/list':
        answer = link.ask({'op': _OP_TOOLS})
        if answer is None:
            return {'tools': []}, None, ''
        return {'tools': answer['tools']}, None, ''
    if method == 'tools/call':
        answer = link.ask(
            {
                'op': _OP_CALL,
                'name': params.get('name'),
                'args': params.get('arguments') or {},
            }
        )
        if answer is None:
            answer = {'text': _GONE, 'is_error': True}
        return (
            {
                'content': [{'type': 'text', 'text': answer['text']}],
                'isError': answer['is_error'],
            },
            None,
            '',
        )
    return None, -32601, f'{method} is not a method this server has'


def serve(socket_path, stdin=None, stdout=None):
    """Read JSON-RPC from stdin, answer on stdout, until EOF. Never raises on a bad line:
    a vendor CLI that sends something unexpected must get an error object back, not a dead
    server it will report as 'the MCP server crashed'."""
    stdin = stdin if stdin is not None else sys.stdin
    stdout = stdout if stdout is not None else sys.stdout
    link = _Link(socket_path)
    for line in stdin:
        if not line.strip():
            continue
        try:
            request = json.loads(line)
        except ValueError:
            continue
        rid = request.get('id')
        try:
            result, code, message = _result(link, request)
        except Exception as exc:  # noqa: BLE001 — the client reads the failure, we stay up
            result, code, message = None, -32603, f'{type(exc).__name__}: {str(exc)[:120]}'
        if rid is None:
            continue  # a notification takes no reply
        reply = {'jsonrpc': '2.0', 'id': rid}
        if code is None:
            reply['result'] = result
        else:
            reply['error'] = {'code': code, 'message': message}
        stdout.write(json.dumps(reply) + '\n')
        stdout.flush()


if __name__ == '__main__':
    serve(sys.argv[1])
