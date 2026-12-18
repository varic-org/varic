"""A turn with `tools=[]` and a plain sources object offers the CLI those proxies and
nothing else.

The desktop backend's chat turn runs the Claude CLI on a subscription token with the
backend's own reader tools mounted as a sources object (`devtools/subscription_llm.py`).
That turn must not be able to read or run anything else. Pinned here, on the real
`turnkit.options`, the real SDK option type and the real SDK argv builder (nothing is
spawned):

  * no harness file tool is registered -- their bodies read a folder directly;
  * the allowlist is exactly the proxies; the default-deny gate refuses a native tool, an
    unregistered catalog tool, and any name it was not given;
  * the argv disables every built-in tool and every settings source, and carries no token;
  * a `SubscriptionToken` hands the CLI a throwaway HOME and config folder, the token in
    the environment, and no other credential -- whatever this process's environment holds.

Run from services/:
    python -m unittest llm_core.harnesses.claude.tests.test_reader_tools_only -v
"""

import asyncio
import os
import unittest
from unittest import mock

from claude_agent_sdk._internal.transport.subprocess_cli import SubprocessCLITransport

from .. import turnkit
from ..auth import SubscriptionToken

TOKEN = 'sk-ant-oat01-FAKE-reader-tools-only'
NATIVE = ('Read', 'Bash', 'Write', 'Edit', 'Glob', 'Grep', 'WebFetch', 'Task', 'ToolSearch')


class Reader:
    """The shape `subscription_llm.ReaderTools` and `setup_engine.shell.SetupShell` share."""

    call_cap = 40

    def __init__(self):
        self.calls = []

    def tools(self):
        schema = {'type': 'object', 'properties': {'path': {'type': 'string'}}}
        return [
            {'name': 'read_file', 'description': 'read', 'input_schema': schema},
            {'name': 'grep_code', 'description': 'grep', 'input_schema': schema},
        ]

    def withdrawn(self, _name):
        return 'cap reached' if len(self.calls) >= 2 else ''

    def call(self, name, args):
        self.calls.append((name, args))
        return 'ok', False


def _flag(argv, name):
    for i, arg in enumerate(argv):
        if arg == name:
            return argv[i + 1]
        if arg.startswith(name + '='):
            return arg.split('=', 1)[1]
    return None


class OnlyTheProxiesAreOffered(unittest.TestCase):
    def setUp(self):
        ambient = {
            'ANTHROPIC_API_KEY': 'sk-ant-AMBIENT',
            'ANTHROPIC_AUTH_TOKEN': 'ambient-auth',
            'ANTHROPIC_BASE_URL': 'http://127.0.0.1:9',
            'VARIC_ORCH_OAUTH_TOKENS': '{"7": "another-projects-token"}',
            'VARIC_INSTALL_SECRET': 'the-desktop-servers-own-secret',
            'VARIC_HOST_TOKEN': 'the-apps-own-token',
            'HOME': '/Users/someone',
            'PATH': '/usr/bin:/bin',
        }
        patcher = mock.patch.dict(os.environ, ambient)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.reader = Reader()
        self.turn = turnkit.Turn(40, 'cap', None, None)
        self.options = turnkit.options(
            self.turn,
            system='sys',
            model='claude-sonnet-5-5',
            max_turns=8,
            project_root='/tmp/an-empty-folder',
            tools=[],
            sources=self.reader,
            oauth_token=SubscriptionToken(
                TOKEN, config_dir='/tmp/a-throwaway-home', cli_path='/opt/x/claude'
            ),
        )
        self.argv = SubprocessCLITransport(prompt='', options=self.options)._build_command()

    def decide(self, tool_name):
        out = asyncio.run(self.turn.hook({'tool_name': tool_name, 'tool_input': {}}, 't1', None))
        return out['hookSpecificOutput']['permissionDecision']

    def test_the_allowlist_is_the_proxies_and_no_harness_file_tool_is_registered(self):
        proxies = ['mcp__orch_sources__grep_code', 'mcp__orch_sources__read_file']
        self.assertEqual(self.options.allowed_tools, proxies)
        self.assertEqual(set(self.options.mcp_servers), {'orch_chat_tools', 'orch_sources'})
        listed = {}
        for name, config in self.options.mcp_servers.items():
            from mcp.types import ListToolsRequest

            handler = config['instance'].request_handlers[ListToolsRequest]
            result = asyncio.run(handler(ListToolsRequest(method='tools/list')))
            listed[name] = sorted(t.name for t in result.root.tools)
        self.assertEqual(
            listed, {'orch_chat_tools': [], 'orch_sources': ['grep_code', 'read_file']}
        )

    def test_the_gate_lets_the_proxies_through_and_refuses_everything_else(self):
        self.assertEqual(self.decide('mcp__orch_sources__read_file'), 'allow')
        for name in (*NATIVE, 'mcp__orch_chat_tools__read_file', 'mcp__orch_chat_tools__edit_file',
                     'mcp__someone_elses__tool', 'mcp__orch_sources__run', ''):  # fmt: skip
            self.assertEqual(self.decide(name), 'deny', name)

    def test_the_proxies_own_cap_withdraws_them(self):
        self.reader.calls = [1, 2]
        self.assertEqual(self.decide('mcp__orch_sources__read_file'), 'deny')

    def test_the_argv_disables_every_builtin_tool_and_settings_source_and_holds_no_token(self):
        self.assertEqual(self.argv[0], '/opt/x/claude')  # the caller's CLI, not a bundled one
        self.assertEqual(_flag(self.argv, '--tools'), '')
        self.assertEqual(_flag(self.argv, '--setting-sources'), '')
        self.assertEqual(_flag(self.argv, '--permission-mode'), 'default')
        disallowed = (_flag(self.argv, '--disallowedTools') or '').split(',')
        for name in ('Read', 'Bash', 'Write', 'Edit', 'Glob', 'Grep', 'WebFetch', 'Task'):
            self.assertIn(name, disallowed)
        self.assertEqual(
            _flag(self.argv, '--allowedTools'),
            'mcp__orch_sources__grep_code,mcp__orch_sources__read_file',
        )
        for forbidden in ('--dangerously-skip-permissions', '--add-dir', '--plugin-dir',
                          '--continue', '--settings'):  # fmt: skip
            self.assertFalse([a for a in self.argv if a.startswith(forbidden)], forbidden)
        self.assertNotIn(TOKEN, ' '.join(self.argv))
        self.assertEqual(self.options.cwd, '/tmp/an-empty-folder')

    def test_the_cli_gets_the_token_a_throwaway_home_and_no_other_credential(self):
        env = self.options.env
        self.assertEqual(env['CLAUDE_CODE_OAUTH_TOKEN'], TOKEN)
        self.assertIs(type(env['CLAUDE_CODE_OAUTH_TOKEN']), str)
        self.assertEqual(env['HOME'], '/tmp/a-throwaway-home')
        self.assertEqual(env['CLAUDE_CONFIG_DIR'], '/tmp/a-throwaway-home/.claude')
        # Blanked, not dropped: the SDK lays this over the parent's environment.
        for name in ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_BASE_URL',
                     'VARIC_ORCH_OAUTH_TOKENS', 'VARIC_INSTALL_SECRET', 'VARIC_HOST_TOKEN'):  # fmt: skip
            self.assertEqual(env[name], '', name)
        self.assertEqual(env['PATH'], '/usr/bin:/bin')  # what a CLI needs still arrives
        kept = {k for k, v in env.items() if v}
        self.assertEqual(
            kept - set(os.environ),
            {'CLAUDE_CODE_OAUTH_TOKEN', 'CLAUDE_CONFIG_DIR', 'CLAUDE_CODE_MAX_OUTPUT_TOKENS'},
        )

    def test_a_plain_token_keeps_this_process_s_home(self):
        # Every existing caller: unchanged.
        options = turnkit.options(
            turnkit.Turn(4, 'cap', None, None),
            system='s',
            model='m',
            max_turns=4,
            oauth_token=TOKEN,
        )
        self.assertEqual(options.env['HOME'], '/Users/someone')
        self.assertNotIn('CLAUDE_CONFIG_DIR', options.env)
        self.assertEqual(options.env['ANTHROPIC_BASE_URL'], 'http://127.0.0.1:9')


if __name__ == '__main__':
    unittest.main()
