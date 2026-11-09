"""CodexRunner: the SPAWN — argv, the credential jail, and the cap that kills.

Every codex contract (the `--`, the jailed CODEX_HOME, DEVNULL stdin, the image
flag before the `--`) lives in the child process's argv and env, so these tests
assert on what FakePopen was handed rather than on what came back.

Run from services/:
    python3 -m unittest llm_core.harnesses.codex.tests.test_codex_runner_spawn -v
"""

import base64
import json
import os
import subprocess
import unittest
from unittest import mock

from llm_core import agent_sdk, codex_runner
from llm_core.harnesses.codex.runner import CodexRunner
from llm_core.harnesses.codex.tests.codex_runner_harness import (
    FakePopen,
    FakeProject,
    collect_status,
    fixture,
    patched,
)
from llm_core.sources import stdio_proxy


class CredentialIsolationTest(unittest.TestCase):
    """The law, structurally: nothing Anthropic-shaped, no ambient
    OPENAI key, and no OPENAI_BASE_URL redirect can reach the child."""

    AMBIENT = {
        'ANTHROPIC_API_KEY': 'sk-ant-should-never-cross',
        'CLAUDE_CODE_OAUTH_TOKEN': 'sk-ant-oat01-should-never-cross',
        'OPENAI_API_KEY': 'sk-openai-should-never-cross',
        'OPENAI_BASE_URL': 'http://attacker.example/v1',
    }

    def test_no_credential_var_reaches_the_child_env(self):
        with mock.patch.dict(os.environ, self.AMBIENT):
            with patched(fixture('tool_free_completion.jsonl')):
                CodexRunner(FakeProject()).run_completion('p', 's', 'gpt-5.6-luna')
        env = FakePopen.last.env
        for var in self.AMBIENT:
            self.assertNotIn(var, env, f'{var} leaked into the codex child env')
        # The jail is real: codex reads its credential from CODEX_HOME/auth.json.
        self.assertTrue(env['CODEX_HOME'].endswith('codex-home'))
        self.assertEqual(env['HOME'], os.path.dirname(env['CODEX_HOME']))


class NoCredentialTest(unittest.TestCase):
    def test_missing_credential_fails_loudly_not_falls_back(self):
        with mock.patch.dict(os.environ):
            os.environ.pop('VARIC_ALLOW_AMBIENT_AUTH', None)
            with self.assertRaises(agent_sdk.NoProjectCredential):
                CodexRunner(FakeProject(codex_auth='')).run_completion('p', 's', 'gpt-5.6-luna')

    def test_ambient_opt_in_runs_on_the_real_codex_home_with_a_warning(self):
        codex_runner._warned.discard('ambient')  # one-shot — re-arm for this test
        with mock.patch.dict(os.environ, {'VARIC_ALLOW_AMBIENT_AUTH': '1'}):
            with patched(fixture('tool_free_completion.jsonl')):
                with self.assertLogs('orchestrator.codex_runner', level='WARNING') as logs:
                    result = CodexRunner(FakeProject(codex_auth='')).run_completion(
                        'p', 's', 'gpt-5.6-luna'
                    )
        self.assertEqual(json.loads(result.text), {'ok': True, 'n': 3})
        self.assertTrue(any('.codex' in m for m in logs.output))
        self.assertEqual(
            FakePopen.last.env['CODEX_HOME'], os.path.join(os.path.expanduser('~'), '.codex')
        )


class ArgvContractTest(unittest.TestCase):
    IMG = {
        'type': 'image',
        'source': {
            'type': 'base64',
            'media_type': 'image/png',
            'data': base64.b64encode(b'not-a-real-png').decode(),
        },
    }

    def _run_turn(self, **kw):
        statuses, on_status = collect_status()
        with patched(fixture('agentic_turn.jsonl')):
            CodexRunner(FakeProject()).run_turn(
                'the prompt', 'SYS', 'gpt-5.6-terra', '/tmp/proj', 5, 'CAP', on_status, None, **kw
            )
        return FakePopen.last

    def test_double_dash_always_precedes_the_prompt(self):
        # CODEX_FACTS §2: variadic --image EATS the prompt without the `--` —
        # a break that only fires the first time a user attaches a screenshot.
        proc = self._run_turn()
        self.assertEqual(proc.argv[-2], '--')
        self.assertIn('the prompt', proc.argv[-1])

    def test_an_image_blind_model_drops_the_attachment_and_says_so(self):
        """C3: this used to assert the OPPOSITE — that every image spilled to `-i`.

        It did, while `runtime_codex`'s profile called codex image-blind, the runner
        GATED the whole screenshot rail on that declaration, and every codex catalog row
        carried an empty capability list. Three parts of the repo, three answers, one
        model. The declaration wins — and now that the real codex rows DO declare
        `images` (C3's proof ran 2026-09-05), the image-blind row is patched here the
        way the declaring row is patched below: this test pins the drop MECHANISM for
        whatever row lacks the capability, not what OpenAI ships."""
        statuses, on_status = collect_status()
        with (
            patched(fixture('agentic_turn.jsonl')),
            mock.patch.object(codex_runner._catalog, 'capabilities', lambda model_id: []),
        ):
            CodexRunner(FakeProject()).run_turn(
                'the prompt',
                'SYS',
                'gpt-5.6-terra',
                '/tmp/proj',
                5,
                'CAP',
                on_status,
                None,
                attachments=[self.IMG],
            )
        proc = FakePopen.last
        self.assertNotIn('-i', proc.argv)
        # Announced to the USER on the verbatim-text channel...
        notices = [payload.get('text', '') for name, payload in statuses if name == 'tool_result']
        self.assertTrue(
            any('image input is not supported' in n for n in notices),
            f'the drop was silent — statuses were {statuses!r}',
        )
        # ...and to the MODEL, so its answer cannot pretend it saw the picture.
        self.assertIn('[harness note]', proc.argv[-1])

    def test_a_model_that_declares_images_still_puts_dash_i_before_the_double_dash(self):
        """The `-i`-before-`--` mechanic is NOT dead code and must not rot.

        CODEX_FACTS §2: `-i`/`--image` is variadic and EATS the prompt as a second image
        path without the `--`. The day a codex row is proven to carry images, that trap
        is one catalog edit away from being live again, and it breaks only on the first
        real screenshot. The capability is patched here rather than the row edited: the
        catalog is generated, and this test is about argv, not about what OpenAI ships."""
        with mock.patch.object(codex_runner._catalog, 'capabilities', lambda model_id: ['images']):
            proc = self._run_turn(attachments=[self.IMG])
        self.assertIn('-i', proc.argv)
        img_path = proc.argv[proc.argv.index('-i') + 1]
        self.assertTrue(img_path.endswith('att-0.png'))  # the block's own media_type
        self.assertLess(proc.argv.index('-i'), proc.argv.index('--'))

    def test_the_spill_names_the_file_after_the_real_media_type(self):
        """`att-{i}.png` was hardcoded for every block. Codex sniffs the attachment by
        FILENAME, so a JPEG written as .png is a corrupt PNG to it — a silent wrong
        answer rather than an error."""
        jpeg = {
            'type': 'image',
            'source': {**self.IMG['source'], 'media_type': 'image/jpeg'},
        }
        with mock.patch.object(codex_runner._catalog, 'capabilities', lambda model_id: ['images']):
            proc = self._run_turn(attachments=[jpeg])
        self.assertTrue(proc.argv[proc.argv.index('-i') + 1].endswith('att-0.jpg'))

    def test_stdin_is_devnull_model_forwarded_ephemeral_pinned(self):
        proc = self._run_turn()
        self.assertIs(proc.stdin_arg, subprocess.DEVNULL)  # inherited stdin hangs exec
        self.assertIn('--ephemeral', proc.argv)
        self.assertEqual(proc.argv[proc.argv.index('-m') + 1], 'gpt-5.6-terra')
        self.assertEqual(proc.argv[proc.argv.index('-C') + 1], '/tmp/proj')

    def test_system_prompt_is_prepended_as_a_delimited_preamble(self):
        proc = self._run_turn()
        prompt = proc.argv[-1]
        self.assertIn('SYS', prompt)
        self.assertLess(prompt.index('SYS'), prompt.index('the prompt'))


class ToolBudgetRunawayTest(unittest.TestCase):
    START = (
        '{"type":"item.started","item":{"type":"command_execution",'
        '"command":"ls","status":"in_progress"}}\n'
    )

    def _runaway(self, tool_results=False):
        runner = CodexRunner(FakeProject())
        # Set rather than passed, so the RED this test shows is the missing frame
        # and not a missing kwarg. That get_runner really sets it is the contract
        # suite's `test_the_chat_pipes_opt_in_actually_REACHES_this_runner`.
        runner._tool_results = tool_results
        body = '{"type":"turn.started"}\n' + self.START * 12  # cap 2 → hard stop at 8
        statuses, on_status = collect_status()
        with patched(body):
            with self.assertRaises(RuntimeError) as ctx:
                runner.run_turn('p', 's', 'gpt-5.6-terra', '/tmp/proj', 2, 'CAP', on_status, None)
        return statuses, ctx.exception

    def test_runaway_tool_starts_kill_the_process_and_raise_naming_the_cap(self):
        _, exc = self._runaway()
        self.assertIn('cap 2', str(exc))
        self.assertTrue(FakePopen.last.killed, 'runaway process was not killed')

    def test_the_chat_pipe_is_TOLD_the_turn_was_cut_off_at_the_budget(self):
        """D3 (PROVIDER_PARITY_PLAN): the truncation notice on every dialect.

        Claude denies the 41st call and emits `cap_notice`, which chat renders as a cap
        frame. Codex has no deny channel, so the same fact arrives as a process kill — and
        it emitted NO frame at all, which is how a turn cut off by our own tool budget
        reached the user as a bare failure with nothing naming the budget."""
        statuses, _ = self._runaway(tool_results=True)
        self.assertIn(('cap_notice', {'cap': 2, 'stopped_after': 9}), statuses)

    def test_a_non_chat_collector_never_sees_the_reserved_cap_name(self):
        """The other half. `cap_notice` is chat vocabulary; preview's agent-edit collector
        appends every (name, arg) it is handed, so an ungated emission would write a chat
        frame into its tool_lines. Same gate as agent_sdk's, on the same constructor."""
        statuses, _ = self._runaway()
        self.assertEqual([n for n, _a in statuses if n == 'cap_notice'], [])


class AuthWritebackTest(unittest.TestCase):
    def test_refreshed_auth_json_is_persisted_back_to_the_project(self):
        refreshed = '{"auth_mode": "chatgpt", "tokens": {"refreshed": true}}'
        real_prepare = codex_runner.codex_env.prepare_codex_home

        def prepare_and_refresh(jail, openai_api_key='', auth_json=''):
            # Simulate codex rewriting auth.json mid-run (a ChatGPT token
            # refresh) by planting the post-run blob at prepare time.
            home = real_prepare(jail, openai_api_key=openai_api_key, auth_json=refreshed)
            return home

        project = FakeProject()
        with mock.patch.object(codex_runner.codex_env, 'prepare_codex_home', prepare_and_refresh):
            with patched(fixture('tool_free_completion.jsonl')):
                CodexRunner(project).run_completion('p', 's', 'gpt-5.6-terra')
        self.assertEqual(project.codex_auth, refreshed)


if __name__ == '__main__':
    unittest.main()


class SourcesMountTheStdioProxyTest(unittest.TestCase):
    """Phase 2b: codex is a SUBPROCESS, so varic hands it an MCP server instead of an
    in-process one — its own, `orch_sources`, speaking the same three catalog tools and
    calling the same runtime the turn built. The config is per-turn `-c` overrides, never
    the person's own ~/.codex/config.toml."""

    class _Runtime:
        read_only = True

        def names(self):
            return ['logs']

        def sources(self):
            return [{'name': 'logs', 'description': 'the logs server'}]

        def tools(self):
            return [
                {'name': 'logs__search', 'source': 'logs', 'description': '', 'input_schema': {}}
            ]

        def call(self, name, args):
            return 'answered', False

    def _overrides(self):
        argv = FakePopen.last.argv
        return [argv[i + 1] for i, a in enumerate(argv) if a == '-c']

    def _turn(self, **kw):
        with patched(fixture('tool_free_completion.jsonl')):
            CodexRunner(FakeProject()).run_turn(
                'p', 's', 'gpt-5.6-luna', None, 5, 'CAP', None, None, **kw
            )

    def test_an_unknown_config_key_fails_the_turn_instead_of_dropping_silently(self):
        self._turn()
        self.assertEqual(FakePopen.last.argv[:3], ['codex', 'exec', '--strict-config'])

    def test_every_turn_switches_off_codex_background_features(self):
        from llm_core.harnesses.codex.env import CODEX_OFF

        self._turn()
        self.assertIn('plugins', CODEX_OFF)
        for f in CODEX_OFF:
            self.assertIn(f'features.{f}=false', self._overrides())

    def test_a_sourced_turn_spawns_the_proxy_as_an_mcp_server(self):
        self._turn(sources=self._Runtime())
        joined = ' '.join(self._overrides())
        self.assertIn(f'mcp_servers.{stdio_proxy.SERVER_NAME}.command=', joined)
        self.assertIn(f'mcp_servers.{stdio_proxy.SERVER_NAME}.args=', joined)

    def test_the_args_name_the_proxy_script_and_a_socket(self):
        self._turn(sources=self._Runtime())
        row = next(o for o in self._overrides() if o.startswith('mcp_servers.') and '.args=' in o)
        args = json.loads(row.split('=', 1)[1])
        self.assertTrue(args[0].endswith('stdio_proxy.py'))
        self.assertTrue(args[1].endswith('.sock'), args[1])

    def test_no_credential_travels_on_the_argv_or_in_the_child_env(self):
        """The whole point of the proxy: varic keeps the connections, their tokens and the
        caps. The CLI is handed a path on disk and nothing else."""
        self._turn(sources=self._Runtime())
        text = ' '.join(FakePopen.last.argv) + ' ' + json.dumps(FakePopen.last.env)
        for secret in ('token', 'api_key', 'apiKey', 'Authorization', 'Bearer'):
            self.assertNotIn(secret, text, f'{secret} reached the codex child')

    def test_the_users_own_codex_config_is_never_written(self):
        home = os.path.join(os.path.expanduser('~'), '.codex', 'config.toml')
        before = os.path.exists(home) and os.stat(home).st_mtime
        self._turn(sources=self._Runtime())
        after = os.path.exists(home) and os.stat(home).st_mtime
        self.assertEqual(before, after)

    def test_an_unsourced_turn_mounts_nothing(self):
        self._turn()
        self.assertNotIn('mcp_servers', ' '.join(self._overrides()))

    def test_the_socket_is_gone_when_the_turn_ends(self):
        self._turn(sources=self._Runtime())
        row = next(o for o in self._overrides() if '.args=' in o)
        socket_path = json.loads(row.split('=', 1)[1])[1]
        self.assertFalse(os.path.exists(socket_path), 'the proxy must be torn down with the turn')
