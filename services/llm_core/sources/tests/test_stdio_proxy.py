"""varic's OWN stdio MCP server, driven by a FAKE CLI — Phase 2b's whole contract.

A vendor CLI (codex) runs in a child process and cannot be handed an in-process
tool server. It CAN spawn an MCP server over stdio, so varic ships one: the child speaks
JSON-RPC on stdin/stdout, and behind it is the SAME `SourcesRuntime` the turn built, reached
over a unix socket. What is pinned here is exactly that — the three catalog tools and
nothing else on the wire, every call landing on the PARENT's runtime (so the budget, the
read-only withholding and the honesty account stay one object), and a credential never
travelling on the child's argv or in its environment.

Hermetic: the client is this file, the server is `python3 stdio_proxy.py <socket>`, and the
runtime is a fake with the same surface `test_catalog.py` uses. No `codex` binary, no
network, no real MCP SDK.

Run from services/:
    python3 -m unittest llm_core.sources.tests.test_stdio_proxy -v
"""

import json
import os
import subprocess
import sys
import time
import unittest

from llm_core.sources import catalog, stdio_proxy


class _Runtime:
    """A `SourcesRuntime` as far as the catalog cares — the shape `test_catalog` uses."""

    def __init__(self, names=('logs', 'metrics')):
        self._names = list(names)
        self.calls = []
        self.read_only = True

    def names(self):
        return list(self._names)

    def sources(self):
        return [{'name': n, 'description': f'the {n} server'} for n in self._names]

    def tools(self):
        return [
            {
                'name': f'{n}__search',
                'source': n,
                'description': f'search the {n}',
                'input_schema': {
                    'type': 'object',
                    'properties': {'q': {'type': 'string'}},
                    'required': ['q'],
                },
            }
            for n in self._names
        ]

    def call(self, name, args):
        self.calls.append((name, args))
        return f'{name} answered {args.get("q", "")}', False


class _FakeCli:
    """The vendor CLI's half: spawn the proxy and speak MCP stdio JSON-RPC at it."""

    def __init__(self, command):
        self.proc = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            bufsize=1,
        )
        self._id = 0

    def request(self, method, params=None):
        self._id += 1
        payload = {'jsonrpc': '2.0', 'id': self._id, 'method': method}
        if params is not None:
            payload['params'] = params
        self.proc.stdin.write(json.dumps(payload) + '\n')
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            raise AssertionError(f'the proxy answered nothing to {method}: {self.stderr()}')
        return json.loads(line)

    def notify(self, method):
        self.proc.stdin.write(json.dumps({'jsonrpc': '2.0', 'method': method}) + '\n')
        self.proc.stdin.flush()

    def stderr(self):
        try:
            return self.proc.stderr.read()
        except Exception:  # noqa: BLE001 — a teardown read, never the point of a failure
            return ''

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=10)
        except Exception:  # noqa: BLE001 — best-effort teardown
            self.proc.kill()
        for pipe in (self.proc.stdout, self.proc.stderr):
            try:
                pipe.close()
            except Exception:  # noqa: BLE001 — teardown
                pass


class _Base(unittest.TestCase):
    def setUp(self):
        self.runtime = _Runtime()
        self.host = stdio_proxy.ProxyHost(self.runtime)
        self.addCleanup(self.host.close)
        self.cli = _FakeCli(self.host.command)
        self.addCleanup(self.cli.close)
        self.cli.request('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}})
        self.cli.notify('notifications/initialized')

    def _tools(self):
        return self.cli.request('tools/list')['result']['tools']

    def _call(self, name, args):
        return self.cli.request('tools/call', {'name': name, 'arguments': args})['result']

    def _text(self, result):
        return '\n'.join(b.get('text', '') for b in result['content'])


class TheProxyServesTheCatalogAndNothingElse(_Base):
    def test_it_lists_exactly_the_three_catalog_tools(self):
        self.assertEqual([t['name'] for t in self._tools()], list(catalog.NAMES))

    def test_no_servers_own_tool_is_on_the_wire(self):
        names = [t['name'] for t in self._tools()]
        self.assertNotIn('logs__search', names, "a source's own tools never reach the CLI")

    def test_every_tool_carries_the_mcp_spelling_of_its_schema(self):
        for spec in self._tools():
            self.assertIn('inputSchema', spec, spec['name'])
            self.assertNotIn('input_schema', spec, spec['name'])
            self.assertEqual(spec['inputSchema']['type'], 'object')
            self.assertTrue(spec['description'])

    def test_the_names_are_the_packages_own(self):
        """Not a copy: the proxy reads `catalog.catalog_tools`, like every other dialect."""
        self.assertEqual(
            [t['name'] for t in self._tools()],
            [t['name'] for t in catalog.catalog_tools(self.runtime)],
        )


class EveryCallLandsOnTheTurnsOwnRuntime(_Base):
    def test_sources_answers_from_the_parents_runtime(self):
        text = self._text(self._call('sources', {}))
        self.assertIn('logs — the logs server', text)
        self.assertIn('metrics — the metrics server', text)

    def test_source_tools_lists_one_servers_tools(self):
        text = self._text(self._call('source_tools', {'source': 'logs'}))
        self.assertIn('search(q: string)', text)

    def test_source_call_reaches_the_parents_runtime_not_a_second_one(self):
        result = self._call(
            'source_call', {'source': 'logs', 'tool': 'search', 'args': {'q': 'boom'}}
        )
        self.assertFalse(result.get('isError'))
        self.assertIn('answered boom', self._text(result))
        self.assertEqual(
            self.runtime.calls,
            [('logs__search', {'q': 'boom'})],
            'the call must land on the runtime the TURN built — a child that dialled its '
            'own sessions would have its own budget, its own caps and its own account',
        )

    def test_an_unknown_source_is_an_answer_the_model_can_read(self):
        result = self._call('source_tools', {'source': 'nope'})
        self.assertTrue(result.get('isError'))
        self.assertIn('not a source this project is connected to', self._text(result))

    def test_an_unknown_tool_is_an_error_result_not_a_dead_server(self):
        result = self._call('tools/nope', {})
        self.assertTrue(result.get('isError'))
        self.assertEqual([t['name'] for t in self._tools()], list(catalog.NAMES))


class TheHandshakeIsAnMcpHandshake(unittest.TestCase):
    def test_initialize_declares_tools_and_names_the_server(self):
        host = stdio_proxy.ProxyHost(_Runtime())
        self.addCleanup(host.close)
        cli = _FakeCli(host.command)
        self.addCleanup(cli.close)
        result = cli.request('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}})[
            'result'
        ]
        self.assertEqual(result['protocolVersion'], '2025-06-18')
        self.assertIn('tools', result['capabilities'])
        self.assertEqual(result['serverInfo']['name'], stdio_proxy.SERVER_NAME)

    def test_an_unknown_method_is_a_jsonrpc_error_not_a_crash(self):
        host = stdio_proxy.ProxyHost(_Runtime())
        self.addCleanup(host.close)
        cli = _FakeCli(host.command)
        self.addCleanup(cli.close)
        cli.request('initialize', {})
        self.assertEqual(cli.request('resources/list')['error']['code'], -32601)
        self.assertEqual(cli.request('ping')['result'], {})


class ALongTmpdirStillServes(unittest.TestCase):
    def test_a_tmpdir_too_long_for_a_unix_socket_still_binds_and_answers(self):
        import shutil
        import tempfile
        from unittest import mock

        deep = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, deep, ignore_errors=True)
        long_dir = os.path.join(deep, 'x' * 90)
        os.makedirs(long_dir)
        with mock.patch.object(tempfile, 'tempdir', long_dir):
            host = stdio_proxy.ProxyHost(_Runtime())
        self.addCleanup(host.close)
        self.assertLess(len(host.socket_path.encode()), 104)
        cli = _FakeCli(host.command)
        self.addCleanup(cli.close)
        self.assertEqual(cli.request('ping')['result'], {})


class NothingSecretTravelsToTheChild(unittest.TestCase):
    """THE REASON THE PROXY EXISTS. varic owns the connections, their tokens, the caps and
    the honesty report; the CLI is only a client. So the whole of what the CLI is told is a
    path on disk, and the directory's mode is what keeps other users off it."""

    def test_the_command_carries_a_socket_path_and_nothing_else(self):
        host = stdio_proxy.ProxyHost(_Runtime())
        self.addCleanup(host.close)
        self.assertEqual(len(host.command), 3)
        self.assertEqual(host.command[0], sys.executable)
        self.assertTrue(host.command[1].endswith('stdio_proxy.py'))
        self.assertEqual(host.command[2], host.socket_path)

    def test_the_socket_lives_in_a_directory_only_this_user_can_open(self):
        host = stdio_proxy.ProxyHost(_Runtime())
        self.addCleanup(host.close)
        mode = os.stat(os.path.dirname(host.socket_path)).st_mode & 0o777
        self.assertEqual(mode, 0o700, 'the filesystem IS the access control — there is no token')

    def test_close_takes_the_socket_with_it(self):
        host = stdio_proxy.ProxyHost(_Runtime())
        path = host.socket_path
        host.close()
        self.assertFalse(os.path.exists(path))
        self.assertFalse(os.path.exists(os.path.dirname(path)))

    def test_closing_twice_is_a_no_op(self):
        host = stdio_proxy.ProxyHost(_Runtime())
        host.close()
        host.close()


class AClosedHostDoesNotHangTheChild(unittest.TestCase):
    def test_a_call_after_teardown_is_an_error_the_model_reads(self):
        host = stdio_proxy.ProxyHost(_Runtime())
        cli = _FakeCli(host.command)
        self.addCleanup(cli.close)
        cli.request('initialize', {})
        cli.request('tools/list')
        host.close()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:  # the accept loop closes on its own thread
            result = cli.request('tools/call', {'name': 'sources', 'arguments': {}})['result']
            if result.get('isError'):
                return
        self.fail('a call made after the turn ended must answer, not hang')


class TheProxyRefusesARuntimeItCannotSpeakFor(unittest.TestCase):
    def test_a_workflow_runtime_is_a_TypeError_naming_sources(self):
        """A workflow step is offered its servers WHOLE, one tool per tool — the invariant
        the catalog amendment did not touch. This channel serves the catalog, so a runtime
        that is not a read-only chat one is refused here, and `workflow_llm`'s existing
        `except TypeError` refusal keeps its wording byte for byte."""

        workflow = _Runtime()
        workflow.read_only = False  # `SourcesRuntime`'s own default, and every workflow's
        with self.assertRaises(TypeError) as caught:
            stdio_proxy.mount(workflow)
        self.assertIn('sources', str(caught.exception))


class TheCliSpellingOfACatalogToolIsRecovered(unittest.TestCase):
    """A CLI reports an MCP tool in its OWN spelling, and the chat layer's status renderer
    switches on the bare catalog name — so a person watching a sourced codex turn
    must read "Asking logs..." like every other dialect, not a socket's plumbing."""

    def test_every_separator_a_cli_might_use_resolves_to_the_catalog_name(self):
        for spelling in (
            'orch_sources__source_call',
            'orch_sources.source_call',
            'orch_sources_source_call',
            'orch_sources-source_call',
            'source_call',
        ):
            self.assertEqual(stdio_proxy.bare_tool(spelling), 'source_call', spelling)

    def test_it_strips_only_when_what_is_left_IS_one_of_the_three(self):
        """Membership, not parsing: nothing here guesses at a separator's meaning or at a
        tool's purpose. A name that merely starts with the server's is left alone."""
        for spelling in ('orch_sources__query', 'orch_sources_helper', 'orch_sourcesx'):
            self.assertEqual(stdio_proxy.bare_tool(spelling), spelling)

    def test_another_servers_tool_is_untouched(self):
        self.assertEqual(stdio_proxy.bare_tool('sentry__issues'), 'sentry__issues')
        self.assertEqual(stdio_proxy.bare_tool(''), '')
        self.assertEqual(stdio_proxy.bare_tool(None), '')


class _Shell:
    """A runtime that IS the turn's whole tool surface, the way setup's shell is."""

    owns_its_tools = True

    def __init__(self):
        self.calls = []
        self.gone = ''

    def tools(self):
        return [
            {
                'name': 'run',
                'description': 'run one command',
                'input_schema': {'type': 'object', 'properties': {'argv': {'type': 'array'}}},
            }
        ]

    def withdrawn(self, name):  # noqa: ARG002 — one answer for every tool, as the shell gives
        return self.gone

    def call(self, name, args):
        self.calls.append((name, args))
        return f'exit 0\nran {args.get("argv")}', False


class ARuntimeThatOwnsItsToolsIsServedWhole(_Base):
    """Setup's shell on a vendor CLI: its own tools, its own door, its own refusals."""

    def setUp(self):
        self.runtime = _Shell()
        self.host = stdio_proxy.mount(self.runtime)
        self.addCleanup(self.host.close)
        self.cli = _FakeCli(self.host.command)
        self.addCleanup(self.cli.close)
        self.cli.request('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}})
        self.cli.notify('notifications/initialized')

    def test_it_lists_the_runtimes_own_tools_and_no_catalog(self):
        tools = self._tools()
        self.assertEqual([t['name'] for t in tools], ['run'])
        self.assertIn('inputSchema', tools[0])

    def test_a_call_lands_on_the_runtimes_own_door(self):
        result = self._call('run', {'argv': ['ls']})
        self.assertIn("ran ['ls']", self._text(result))
        self.assertEqual(self.runtime.calls, [('run', {'argv': ['ls']})])

    def test_a_withdrawn_tool_answers_with_the_reason_and_runs_nothing(self):
        self.runtime.gone = 'Shell tools are withdrawn: Stop was pressed.'
        result = self._call('run', {'argv': ['ls']})
        self.assertTrue(result.get('isError'))
        self.assertIn('Stop was pressed', self._text(result))
        self.assertEqual(self.runtime.calls, [])

    def test_only_a_runtime_that_says_so_is_served_whole(self):
        for runtime in (object(), _Runtime()):
            self.assertFalse(stdio_proxy.owns_its_tools(runtime))
        truthy = _Shell()
        truthy.owns_its_tools = 'yes'  # the attribute must BE True
        self.assertFalse(stdio_proxy.owns_its_tools(truthy))


if __name__ == '__main__':
    unittest.main()
