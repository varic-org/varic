"""`toolset.register` — one walk decides the registration AND the allowlist.

Run from services/:
    python -m unittest llm_core.harnesses.claude.tests.test_toolset -v

Hermetic: the SDK's `tool` and `create_sdk_mcp_server` are stand-ins that record what they
were handed, and the sources runtime is a fake with the two members the proxies use
(`tools()`, `call()`). What is pinned is the seam: a source tool lands on the SECOND
server, under the widened allowlist, and its body reaches the runtime — never the CLI.
"""

import asyncio
import unittest

from .. import toolset
from ..permissions import _MCP_SERVER_NAME, _SOURCES_SERVER_NAME, allowed_tools


class _Tool:
    def __init__(self, name, description, schema, fn):
        self.name, self.description, self.schema, self.fn = name, description, schema, fn


def _tool(name, description, schema):
    return lambda fn: _Tool(name, description, schema, fn)


def _server(name, tools=None):
    return {'name': name, 'tools': list(tools or [])}


class _Sources:
    def __init__(self, specs):
        self.specs = specs
        self.calls = []

    def tools(self):
        return list(self.specs)

    def call(self, name, args):
        self.calls.append((name, args))
        return f'{name} says {args.get("text", "")}', name.endswith('broken')


def _register(**kw):
    return toolset.register(_tool, _server, '/repo', None, None, None, **kw)


class TheCatalogHalfIsUnchanged(unittest.TestCase):
    def test_default_turn_registers_the_read_tools_under_the_default_allowlist(self):
        # `query_database` joined the default set in Phase 3 (D2a): it is a read tool like
        # the other two — the engine behind it opens the session read-only and rolls the
        # transaction back — so it registers on every chat turn. The list stays EXACT: a
        # tool that appears here without anyone asserting it is a capability nobody chose.
        servers, allowed, names = _register()
        self.assertEqual(allowed, allowed_tools())
        self.assertEqual(
            [t.name for t in servers[_MCP_SERVER_NAME]['tools']],
            ['read_file', 'grep_code', 'query_database', 'write_output'],
        )
        self.assertNotIn(_SOURCES_SERVER_NAME, servers)
        self.assertEqual(names, {})

    def test_a_narrowed_step_registers_exactly_the_selection(self):
        servers, allowed, _ = _register(tools=['read_file'])
        self.assertEqual([t.name for t in servers[_MCP_SERVER_NAME]['tools']], ['read_file'])
        self.assertEqual(allowed, [f'mcp__{_MCP_SERVER_NAME}__read_file'])

    def test_an_editing_turn_gains_edit_file_in_both_places(self):
        servers, allowed, _ = _register(allow_edits=True)
        self.assertIn('edit_file', [t.name for t in servers[_MCP_SERVER_NAME]['tools']])
        self.assertIn(f'mcp__{_MCP_SERVER_NAME}__edit_file', allowed)


class TheSourceProxies(unittest.TestCase):
    def setUp(self):
        self.sources = _Sources(
            [
                {'name': 'sentry__echo', 'description': 'echo', 'input_schema': {}},
                {
                    'name': 'sentry__broken',
                    'description': 'fails',
                    'input_schema': {'type': 'object', 'properties': {'text': {'type': 'string'}}},
                },
            ]
        )

    def test_they_land_on_the_second_server_and_widen_the_allowlist(self):
        servers, allowed, names = _register(tools=['read_file'], sources=self.sources)
        self.assertEqual(
            [t.name for t in servers[_SOURCES_SERVER_NAME]['tools']],
            ['sentry__echo', 'sentry__broken'],
        )
        self.assertEqual(
            names,
            {
                f'mcp__{_SOURCES_SERVER_NAME}__sentry__echo': 'sentry__echo',
                f'mcp__{_SOURCES_SERVER_NAME}__sentry__broken': 'sentry__broken',
            },
        )
        self.assertEqual(allowed[0], f'mcp__{_MCP_SERVER_NAME}__read_file')
        self.assertEqual(set(allowed[1:]), set(names), 'the widening is exactly the source tools')
        self.assertEqual(
            [t.name for t in servers[_MCP_SERVER_NAME]['tools']],
            ['read_file'],
            'a source tool never lands on the catalog server',
        )

    def test_a_proxy_body_reaches_the_runtime_and_carries_is_error(self):
        servers, _, _ = _register(sources=self.sources)
        echo, broken = servers[_SOURCES_SERVER_NAME]['tools']
        got = asyncio.run(echo.fn({'text': 'hi'}))
        self.assertEqual(
            got, {'content': [{'type': 'text', 'text': 'sentry__echo says hi'}], 'is_error': False}
        )
        got = asyncio.run(broken.fn({'text': 'x'}))
        self.assertTrue(got['is_error'])
        self.assertEqual(
            self.sources.calls,
            [('sentry__echo', {'text': 'hi'}), ('sentry__broken', {'text': 'x'})],
        )

    def test_a_bare_schema_is_filled_so_the_sdk_does_not_read_it_as_a_param_map(self):
        servers, _, _ = _register(sources=self.sources)
        echo, broken = servers[_SOURCES_SERVER_NAME]['tools']
        self.assertEqual(echo.schema, {'type': 'object', 'properties': {}})
        self.assertEqual(broken.schema['properties'], {'text': {'type': 'string'}})

    def test_a_runtime_with_nothing_to_offer_mounts_no_second_server(self):
        servers, allowed, names = _register(sources=_Sources([]))
        self.assertNotIn(_SOURCES_SERVER_NAME, servers)
        self.assertEqual(allowed, allowed_tools())
        self.assertEqual(names, {})


class TheHookAfterTheCap(unittest.TestCase):
    """Driven through the REAL `_run_async` with the SDK client stubbed at connect:
    the real toolset, the real hook, a real `SourcesRuntime` over a fake session."""

    def _turn(self, call_cap, calls):
        import os
        from unittest import mock

        from claude_agent_sdk import AssistantMessage, TextBlock

        from ....sources.runtime import Budget, Server, SourcesRuntime
        from .. import agent_sdk

        class _Session:
            name = 'sentry'

            def tools(self):
                return [{'name': 'echo', 'description': 'e', 'input_schema': {}}]

            def call(self, name, args, timeout):
                return 'ok', False

            def close(self):
                pass

        events = []
        session = _Session()
        runtime = SourcesRuntime(
            [Server('sentry', session, session.tools())], Budget(call_cap, 600), 5, events.append
        )
        decisions = []

        class StubClient:
            def __init__(self, options=None):
                self.options = options

            async def connect(self):
                pass

            async def query(self, *_a, **_k):
                hook = self.options.hooks['PreToolUse'][0].hooks[0]
                for _ in range(calls):
                    got = await hook(
                        {'tool_name': 'mcp__orch_sources__sentry__echo', 'tool_input': {}},
                        'tu',
                        None,
                    )
                    out = got['hookSpecificOutput']
                    decisions.append(out['permissionDecision'])
                    if out['permissionDecision'] == 'allow':
                        runtime.call('sentry__echo', {})  # what the proxy would do

            def receive_response(self):
                async def gen():
                    yield AssistantMessage(content=[TextBlock(text='done')], model='m')

                return gen()

            async def disconnect(self):
                pass

        seen = {}
        real = agent_sdk._AgentSDKRunner()
        with (
            mock.patch.dict(os.environ, {'VARIC_ALLOW_AMBIENT_AUTH': '1'}),
            mock.patch('claude_agent_sdk.ClaudeSDKClient', StubClient),
            mock.patch(
                'claude_agent_sdk.ClaudeAgentOptions',
                lambda **kw: seen.update(kw) or _Options(kw),
            ),
        ):
            asyncio.run(real._run_async('p', 's', 'm', None, 5, 'cap', None, None, sources=runtime))
        return decisions, events, seen

    def test_past_the_cap_the_hook_denies_and_every_refusal_is_a_withdrawn_row(self):
        decisions, events, _ = self._turn(call_cap=1, calls=3)
        self.assertEqual(decisions, ['allow', 'deny', 'deny'])
        rows = [e for e in events if e['kind'] == 'tool']
        self.assertEqual([r.get('error') for r in rows], [None, 'withdrawn', 'withdrawn'])
        self.assertEqual(len([e for e in events if e['kind'] == 'sources_capped']), 1)

    def test_max_turns_is_widened_by_the_source_cap_but_bounded(self):
        class _S:
            def __init__(self, cap):
                self.call_cap = cap

        base = 5 + 2
        self.assertEqual(toolset.max_turns(5, None), base)
        self.assertEqual(toolset.max_turns(5, _S(3)), base + 3)
        self.assertEqual(toolset.max_turns(5, _S(60)), base + 2 * base)
        _d, _e, options = self._turn(call_cap=60, calls=0)
        self.assertEqual(options['max_turns'], base + 2 * base)


class _Options:
    """`ClaudeAgentOptions` as the stub client reads it: attribute access over kwargs."""

    def __init__(self, kw):
        self.__dict__.update(kw)


if __name__ == '__main__':
    unittest.main()
