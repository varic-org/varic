"""Routing and credential isolation: the model picks the CLI, and the jail holds.

Split out of `test_runtime_dispatch.py` (930 lines, over the ceiling). The D7 invariant
(routing comes from the catalog, not from call sites), the cross-vendor key rule in both
directions, the agent-loop HOME shape, and the throwaway Codex jail that is removed even
when the run raises. The REFUSAL path — what happens when a project has no credential at
all — is `test_runtime_dispatch_refusal.py`.

No network, no real CLI. Run:
    cd services && python3 -m unittest runner.tests.test_runtime_dispatch_route
"""

import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import main  # noqa: E402
import runtime as runtime_seam  # noqa: E402

from runner.runtime.dispatch_harness import _Spy  # noqa: E402


class DispatchTest(unittest.TestCase):
    def setUp(self):
        # These tests assert ROUTING, not credentials, and drive claude_child_env
        # with no credential. Ambient is opt-in since a project with none must
        # refuse rather than borrow the machine's login — so opt in explicitly
        # here instead of weakening the refusal.
        os.environ['VARIC_ALLOW_AMBIENT_AUTH'] = '1'
        self.addCleanup(os.environ.pop, 'VARIC_ALLOW_AMBIENT_AUTH', None)
        self._saved = dict(runtime_seam._REGISTRY)
        self.claude = _Spy('claude', self._saved['claude'])
        self.codex = _Spy('codex', self._saved['codex'])
        runtime_seam._REGISTRY['claude'] = self.claude
        runtime_seam._REGISTRY['codex'] = self.codex
        self._jails = []
        real_mkdtemp = main.tempfile.mkdtemp

        def spy_mkdtemp(*a, **kw):
            d = real_mkdtemp(*a, **kw)
            self._jails.append(d)
            return d

        self._real_mkdtemp = real_mkdtemp
        main.tempfile.mkdtemp = spy_mkdtemp

    def tearDown(self):
        runtime_seam._REGISTRY.clear()
        runtime_seam._REGISTRY.update(self._saved)
        main.tempfile.mkdtemp = self._real_mkdtemp

    # --- routing -----------------------------------------------------------
    def test_model_selects_the_runtime(self):
        self.assertEqual(main.runtime_for('claude-opus-4-8').profile.id, 'claude')
        self.assertEqual(main.runtime_for('gpt-5.6-sol').profile.id, 'codex')
        self.assertEqual(main.runtime_for('endpoint/qwen3:8b').profile.id, 'endpoint')

    def test_an_unknown_or_missing_model_is_refused_never_run_as_claude(self):
        for model in ('claude-typo-9', 'deepseek/chat', 'o3-pro', None, ''):
            with self.subTest(model=model):
                with self.assertRaises(main.UnknownModel) as said:
                    main.runtime_for(model)
                self.assertIn('is not a model Varic knows', str(said.exception))
                with self.assertRaises(main.NoProjectCredential):
                    main.run_model(prompt='p', model=model, extra_env={'ANTHROPIC_API_KEY': 'k'})
        self.assertEqual((self.claude.calls, self.codex.calls), ([], []))

    def test_a_gpt_stage_and_a_claude_stage_coexist(self):
        """The mixed harness in one assertion."""
        main.run_model(prompt='write it', model='claude-opus-4-8')
        main.run_model(prompt='review it', model='gpt-5.6-sol')
        self.assertEqual(len(self.claude.calls), 1)
        self.assertEqual(len(self.codex.calls), 1)
        self.assertEqual(self.claude.calls[0]['prompt'], 'write it')
        self.assertEqual(self.codex.calls[0]['prompt'], 'review it')

    # --- credential isolation ---------------------------------------------
    def test_claude_child_never_sees_the_openai_key(self):
        main.run_model(
            prompt='p',
            model='claude-opus-4-8',
            creds={'provider_keys': {'openai': 'sk-openai-secret'}},
            extra_env={'ANTHROPIC_API_KEY': 'sk-ant-key'},
        )
        env = self.claude.calls[0]['env']
        self.assertEqual(env.get('ANTHROPIC_API_KEY'), 'sk-ant-key')
        self.assertNotIn('OPENAI_API_KEY', env)
        self.assertNotIn('sk-openai-secret', json.dumps(env))

    def test_codex_child_never_sees_the_anthropic_key(self):
        main.run_model(
            prompt='p',
            model='gpt-5.6-sol',
            creds={'provider_keys': {'openai': 'sk-openai-secret'}},
            extra_env={'ANTHROPIC_API_KEY': 'sk-ant-key'},
        )
        env = self.codex.calls[0]['env']
        self.assertNotIn('ANTHROPIC_API_KEY', env)
        self.assertNotIn('CLAUDE_CODE_OAUTH_TOKEN', env)
        self.assertNotIn('sk-ant-key', json.dumps(env))

    def test_codex_key_rides_a_0600_file_not_the_env(self):
        captured = {}

        def capture(**kw):
            captured['env'] = kw['env']
            # read auth.json while the jail still exists
            path = os.path.join(kw['env']['CODEX_HOME'], 'auth.json')
            captured['auth'] = open(path).read()
            captured['mode'] = os.stat(path).st_mode & 0o777
            return 'ok'

        self.codex.run = capture
        main.run_model(
            prompt='p', model='gpt-5.6-sol', creds={'provider_keys': {'openai': 'sk-openai-secret'}}
        )
        blob = json.loads(captured['auth'])
        self.assertEqual(blob['auth_mode'], 'apikey')
        self.assertEqual(blob['OPENAI_API_KEY'], 'sk-openai-secret')
        self.assertEqual(captured['mode'], 0o600, 'auth.json must not be world-readable')
        self.assertNotIn('OPENAI_API_KEY', captured['env'])

    def test_no_key_still_runs_and_writes_no_auth_file(self):
        """Under the AMBIENT dev opt-in (this class's setUp), a keyless codex run
        reaches the CLI's own auth error with no auth.json laid down. Without the
        opt-in it refuses before the spawn — see CodexCredentialRefusalTest."""
        captured = {}

        def capture(**kw):
            captured['home'] = kw['env']['CODEX_HOME']
            captured['exists'] = os.path.exists(os.path.join(captured['home'], 'auth.json'))
            return 'ok'

        self.codex.run = capture
        main.run_model(prompt='p', model='gpt-5.6-sol', creds=None)
        self.assertFalse(captured['exists'])

    def test_call_matches_every_real_adapter_signature(self):
        """The regression guard: run_model must only pass kwargs the target adapter
        actually accepts. `effort` applies on claude (--effort) AND codex
        (model_reasoning_effort) since FB-19 round 2; each adapter gates the value
        against its model's own catalog ladder."""
        for model in ('claude-opus-4-8', 'gpt-5.6-sol'):
            main.run_model(prompt='p', model=model, effort='high')
        self.assertEqual(self.claude.calls[0]['effort'], 'high')
        self.assertEqual(self.codex.calls[0]['effort'], 'high')

    def test_output_is_left_to_the_adapter_default(self):
        """runtime_claude defaults to 'stream-json'. Passing a literal None would
        drop --output-format and silently zero every metric, so an unspecified
        output must not appear in the call at all."""
        main.run_model(prompt='p', model='claude-opus-4-8')
        self.assertNotIn('output', self.claude.calls[0])

    def test_explicit_output_is_forwarded(self):
        main.run_model(prompt='p', model='claude-opus-4-8', output='text')
        self.assertEqual(self.claude.calls[0]['output'], 'text')

    def test_seam_drift_fails_loudly(self):
        """An adapter that cannot take a NON-dialect-specific kwarg is a bug in the
        adapter, and must raise rather than be papered over by dropping the arg."""

        def narrow_run(*, prompt=None, model=None, env=None):
            return 'ok'

        runtime_seam._REGISTRY['claude'] = type(
            'Narrow',
            (),
            {'profile': type('P', (), {'id': 'claude'})(), 'run': staticmethod(narrow_run)},
        )()
        with self.assertRaises(TypeError) as ctx:
            main.run_model(prompt='p', model='claude-opus-4-8', timeout=5)
        self.assertIn('drifted', str(ctx.exception))

    def test_openai_key_from_shapes(self):
        self.assertEqual(main.openai_key_from({'provider_keys': {'openai': ' sk-x '}}), 'sk-x')
        self.assertEqual(main.openai_key_from({'provider_keys': {}}), '')
        self.assertEqual(main.openai_key_from({}), '')
        self.assertEqual(main.openai_key_from(None), '')

    # --- the agent-loop shape ----------------------------------------------
    def test_full_tools_keeps_the_real_home(self):
        """The agent worker runs git/npm in the worktree. Jailing HOME hides
        gitconfig and safe.directory, so every commit the agent makes fails —
        claude_child_env's own docstring excludes this child for that reason."""
        main.run_model(
            prompt='p',
            model='claude-opus-4-8',
            full_tools=True,
            base_env={'HOME': '/home/runner', 'PATH': '/usr/bin'},
        )
        env = self.claude.calls[0]['env']
        self.assertEqual(env['HOME'], '/home/runner')
        self.assertNotIn('CLAUDE_CONFIG_DIR', env)

    def test_without_full_tools_home_is_jailed(self):
        main.run_model(
            prompt='p',
            model='claude-opus-4-8',
            base_env={'HOME': '/home/runner', 'ANTHROPIC_API_KEY': 'sk-ant-k'},
        )
        env = self.claude.calls[0]['env']
        self.assertNotEqual(env['HOME'], '/home/runner')
        self.assertIn('varic-claude-jail-', env['HOME'])

    def test_full_tools_codex_keeps_home_but_still_jails_codex_home(self):
        """Ambient codex config must stay cut even when HOME is real — that is
        what CODEX_HOME is for, and it is also where the key is delivered."""
        main.run_model(
            prompt='p',
            model='gpt-5.6-sol',
            full_tools=True,
            base_env={'HOME': '/home/runner'},
            creds={'provider_keys': {'openai': 'sk-o'}},
        )
        env = self.codex.calls[0]['env']
        self.assertEqual(env['HOME'], '/home/runner')
        self.assertIn('varic-codex-jail-', env['CODEX_HOME'])
        self.assertNotIn('OPENAI_API_KEY', env)

    def test_base_env_replaces_os_environ_and_extra_env_layers_on(self):
        main.run_model(
            prompt='p',
            model='claude-opus-4-8',
            full_tools=True,
            base_env={'HOME': '/h', 'DEVTOOLS_URL': 'https://x'},
            extra_env={'VARIC_RUNNER_TOKEN': 'tok'},
        )
        env = self.claude.calls[0]['env']
        self.assertEqual(env['DEVTOOLS_URL'], 'https://x')
        self.assertEqual(env['VARIC_RUNNER_TOKEN'], 'tok')

    # --- cross-vendor leakage (the full_tools path) -------------------------
    def test_full_tools_codex_does_not_inherit_the_claude_credential(self):
        """The leak this suite originally missed. full_tools passes the CALLER's env
        through, and the agent loop's env has already had apply_claude_auth() run on
        it — so without stripping, a GPT stage in a mixed harness carries the
        project's ANTHROPIC_API_KEY into the codex child."""
        agent_env = {'HOME': '/home/runner'}
        main.apply_claude_auth(
            agent_env, {'auth_mode': 'api_key', 'anthropic_key': 'sk-ant-SECRET'}
        )
        self.assertIn('ANTHROPIC_API_KEY', agent_env)  # the caller really does carry it

        main.run_model(
            prompt='p',
            model='gpt-5.6-sol',
            base_env=agent_env,
            full_tools=True,
            creds={'provider_keys': {'openai': 'sk-o'}},
        )
        env = self.codex.calls[0]['env']
        self.assertNotIn('ANTHROPIC_API_KEY', env)
        self.assertNotIn('CLAUDE_CODE_OAUTH_TOKEN', env)
        self.assertNotIn('sk-ant-SECRET', json.dumps(env))
        self.assertEqual(env['HOME'], '/home/runner')  # still the agent-loop shape

    def test_full_tools_codex_with_a_subscription_token_present(self):
        agent_env = {'HOME': '/h'}
        main.apply_claude_auth(
            agent_env, {'auth_mode': 'subscription', 'oauth_token': 'oat-SECRET'}
        )
        main.run_model(prompt='p', model='gpt-5.6-sol', base_env=agent_env, full_tools=True)
        self.assertNotIn('oat-SECRET', json.dumps(self.codex.calls[0]['env']))

    def test_full_tools_claude_does_not_inherit_an_ambient_openai_key(self):
        main.run_model(
            prompt='p',
            model='claude-opus-4-8',
            full_tools=True,
            base_env={'HOME': '/h', 'OPENAI_API_KEY': 'sk-openai-SECRET'},
        )
        env = self.claude.calls[0]['env']
        self.assertNotIn('OPENAI_API_KEY', env)
        self.assertNotIn('sk-openai-SECRET', json.dumps(env))

    def test_a_vendor_keeps_its_own_credential(self):
        """Stripping must be one-directional per child — not a blanket scrub."""
        main.run_model(
            prompt='p',
            model='claude-opus-4-8',
            full_tools=True,
            base_env={'HOME': '/h', 'ANTHROPIC_API_KEY': 'sk-ant-mine'},
        )
        self.assertEqual(self.claude.calls[0]['env']['ANTHROPIC_API_KEY'], 'sk-ant-mine')

    # --- the jail ----------------------------------------------------------
    def test_jail_is_removed_even_when_the_run_raises(self):
        self.codex.raise_on_run = RuntimeError('boom')
        with self.assertRaises(RuntimeError):
            main.run_model(prompt='p', model='gpt-5.6-sol')
        self.assertTrue(self._jails, 'expected a jail to have been created')
        for d in self._jails:
            self.assertFalse(os.path.exists(d), f'jail leaked: {d}')

    def test_each_run_gets_its_own_jail(self):
        main.run_model(prompt='a', model='gpt-5.6-sol')
        main.run_model(prompt='b', model='gpt-5.6-sol')
        self.assertEqual(len(set(self._jails)), 2)

    def test_an_unspecified_ambient_flag_sends_NO_flag(self):
        """--bare/--safe-mode disable the customer's CLAUDE.md, hooks, MCP and
        skills. Five stages passed no flag before dispatch existed, so computing
        one here silently changed what every existing Claude project reviews
        against. Suppression is opt-in (BARE_WORKER) — the caller states it."""
        main.run_model(
            prompt='p', model='claude-opus-4-8', extra_env={'ANTHROPIC_API_KEY': 'sk-ant-key'}
        )
        self.assertNotIn('ambient_flag', self.claude.calls[0])
        main.run_model(prompt='p', model='gpt-5.6-sol')
        self.assertNotIn('ambient_flag', self.codex.calls[0])

    def test_an_explicit_ambient_flag_is_forwarded(self):
        """The worker computes bare_mode_flag() itself when BARE_WORKER=1."""
        main.run_model(prompt='p', model='claude-opus-4-8', ambient_flag='--safe-mode')
        self.assertEqual(self.claude.calls[0]['ambient_flag'], '--safe-mode')

    def test_codex_env_never_carries_an_openai_key_even_the_boxs_own(self):
        """Codex reads $CODEX_HOME/auth.json. An ambient OPENAI_API_KEY on a shared
        runner box would silently outrank the PROJECT's credential."""
        main.run_model(
            prompt='p',
            model='gpt-5.6-sol',
            full_tools=True,
            base_env={'HOME': '/h', 'OPENAI_API_KEY': 'sk-BOX-ambient'},
            creds={'provider_keys': {'openai': 'sk-PROJECT'}},
        )
        env = self.codex.calls[0]['env']
        self.assertNotIn('OPENAI_API_KEY', env)
        self.assertNotIn('sk-BOX-ambient', json.dumps(env))


if __name__ == '__main__':
    unittest.main()
