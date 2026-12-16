"""A server Varic RUNS, through the owned client (`McpSession(launch=…)`, `mcp_stdio`).

Run from services/:
    python -m unittest llm_core.sources.tests.test_mcp_stdio -v

Real children: a tiny stdio MCP server (the SDK's FastMCP) started by a fake launch, dialled
by the real `build()` with `_dial` patched only to hand over that launch. Pinned: the launch
note joins the source's description line; `vet` refuses a pipeline write before the call
leaves Varic, with a `tool` row and the sentence to the model, and lets it through for a
workflow step or a call a person approved (`asked`); a launch that refuses drops the source
with its sentence; a child that dies early is reported with its REDACTED stderr tail; the
launch is closed and the child is gone after `close()`.
"""

import os
import subprocess
import sys
import tempfile
import textwrap
import time
import types
import unittest

from .. import build, caps
from ..loop_thread import SyncSession
from ..mcp_sdk import McpSession
from ..mcp_stdio import redact

SERVER = textwrap.dedent(
    """
    import os
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations
    server = FastMCP('fake-mongo')
    open(os.environ['PID_FILE'], 'w').write(str(os.getpid()))

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def aggregate(pipeline: list) -> str:
        return f'ran {len(pipeline)} stages'

    server.run('stdio')
    """
)


class _Launch:
    note = 'Use connectionId "preconfigured" for this connection.'

    def __init__(self, command, args=(), env=None, refuse=None, vet=None):
        self.spec = types.SimpleNamespace(command=command, args=tuple(args), env=env or {})
        self.refuse = refuse
        self.closed = 0
        if vet is not None:
            self.vet = vet

    def start(self):
        if self.refuse:
            raise RuntimeError(self.refuse)
        return self.spec

    def close(self):
        self.closed += 1


def _vet(row_read_only):
    def vet(args, read_only):
        writes = '$out' in str(args)
        if writes and row_read_only:
            return 'a read-only MongoDB connection cannot run a pipeline that writes ($out)'
        return (
            'this pipeline writes ($out), and this call may only read'
            if writes and read_only
            else None
        )

    return vet


class _Emit(list):
    def __call__(self, event):
        self.append(event)


def _build(launch, read_only=False, asked=False):
    def dial(source, loop):
        return SyncSession(McpSession(source['name'], None, launch=launch), loop)

    emit = _Emit()
    source = {'name': 'orders', 'transport': 'hosted', 'integration': 'mongodb'}
    runtime = build([source], caps({}), emit, dial=dial, read_only=read_only, asked=asked)
    return runtime, emit


def _pid(path):
    with open(path) as f:
        return int(f.read())


def _zombie(pid):
    try:
        with open(f'/proc/{pid}/stat') as f:
            return f.read().rsplit(')', 1)[1].split()[0] == 'Z'
    except OSError:
        return False


def _gone(pid, within=5.0):
    # Exited counts even unreaped: an orphan's new parent may be a PID 1 that never reaps
    # (the CI box runs `bash -lc` as PID 1), which leaves a zombie `kill(pid, 0)` still finds.
    deadline = time.monotonic() + within
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        if _zombie(pid):
            return True
        time.sleep(0.05)
    return False


class Hosted(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.script = os.path.join(tmp.name, 'server.py')
        self.pid_file = os.path.join(tmp.name, 'pid')
        with open(self.script, 'w') as f:
            f.write(SERVER)

    def launch(self, **kw):
        return _Launch(sys.executable, [self.script], {'PID_FILE': self.pid_file}, **kw)

    def test_offered_described_and_cleaned_up(self):
        launch = self.launch(vet=_vet(row_read_only=False))
        runtime, emit = _build(launch)
        self.assertEqual(runtime.names(), ['orders'])
        self.assertEqual(
            runtime.sources()[0]['description'],
            'orders (mongodb). Use connectionId "preconfigured" for this connection.',
        )
        wire = runtime.tools()[0]['name']
        self.assertEqual(runtime.call(wire, {'pipeline': [{'$out': 'x'}]}), ('ran 1 stages', False))
        pid = _pid(self.pid_file)
        runtime.close()
        self.assertEqual(launch.closed, 1)
        self.assertTrue(_gone(pid), 'the child outlived close()')

    def test_read_only_row_refuses_a_pipeline_write_before_it_leaves(self):
        runtime, emit = _build(self.launch(vet=_vet(row_read_only=True)))
        self.addCleanup(runtime.close)
        wire = runtime.tools()[0]['name']
        text, failed = runtime.call(wire, {'pipeline': [{'$facet': {'a': [{'$out': 'x'}]}}]})
        self.assertTrue(failed)
        self.assertIn('cannot run a pipeline that writes ($out)', text)
        row = [e for e in emit if e['kind'] == 'tool'][-1]
        self.assertTrue(row['error'].startswith('refused — a read-only MongoDB connection'))
        self.assertEqual(runtime.call_log(), [])  # never reached the server
        self.assertEqual(runtime.call(wire, {'pipeline': []}), ('ran 0 stages', False))

    def test_a_read_only_surface_refuses_unless_a_person_approved(self):
        args = {'pipeline': [{'$out': 'x'}]}
        chat, _ = _build(self.launch(vet=_vet(row_read_only=False)), read_only=True)
        self.addCleanup(chat.close)
        self.assertIn('may only read', chat.call(chat.tools()[0]['name'], args)[0])
        agent, _ = _build(self.launch(vet=_vet(row_read_only=False)), read_only=True, asked=True)
        self.addCleanup(agent.close)
        self.assertEqual(agent.call(agent.tools()[0]['name'], args), ('ran 1 stages', False))

    def test_a_refused_launch_drops_the_source_with_its_sentence(self):
        launch = self.launch(refuse='This user can change data (insert on shop).')
        runtime, emit = _build(launch)
        self.assertEqual(runtime.names(), [])
        self.assertEqual(
            runtime.unreached(),
            [{'name': 'orders', 'reason': 'This user can change data (insert on shop).'}],
        )
        self.assertEqual(launch.closed, 1)
        runtime.close()

    def test_a_child_that_dies_is_reported_with_a_redacted_tail(self):
        code = (
            "import sys; sys.stderr.write('boom: mongodb://ro:hunter2@db.example/x?proxyPassword=abc\\n');"
            ' sys.exit(3)'
        )
        launch = _Launch(sys.executable, ['-c', code])
        runtime, _ = _build(launch)
        reason = runtime.unreached()[0]['reason']
        self.assertIn(
            'it said: boom: mongodb://[redacted]@db.example/x?proxyPassword=[redacted]', reason
        )
        self.assertNotIn('hunter2', reason)
        self.assertEqual(launch.closed, 1)
        runtime.close()


class Redact(unittest.TestCase):
    def test_userinfo_and_secret_query_values(self):
        said = redact('x mongodb+srv://u:p@h/?password=a&token=b&appName=c')
        self.assertEqual(
            said, 'x mongodb+srv://[redacted]@h/?password=[redacted]&token=[redacted]&appName=c'
        )


class OrphanCheck(unittest.TestCase):
    """The parent hard-killed: the child sees stdin EOF and exits (no watchdog needed)."""

    def test_child_exits_when_the_parent_is_killed(self):
        with tempfile.TemporaryDirectory() as tmp:
            script, pid_file = os.path.join(tmp, 'server.py'), os.path.join(tmp, 'pid')
            with open(script, 'w') as f:
                f.write(SERVER)
            parent = textwrap.dedent(
                f"""
                import sys, time
                sys.path.insert(0, {os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__))))!r})
                from llm_core.sources.tests.test_mcp_stdio import _Launch, _build
                runtime, _ = _build(_Launch(sys.executable, [{script!r}], {{'PID_FILE': {pid_file!r}}}))
                print('up', flush=True)
                time.sleep(60)
                """
            )
            proc = subprocess.Popen(
                [sys.executable, '-c', parent], stdout=subprocess.PIPE, text=True
            )
            try:
                self.assertEqual(proc.stdout.readline().strip(), 'up')
                child = _pid(pid_file)
            finally:
                proc.kill()
                proc.wait()
                proc.stdout.close()
            self.assertTrue(_gone(child), 'the child outlived a SIGKILLed parent')


if __name__ == '__main__':
    unittest.main()
