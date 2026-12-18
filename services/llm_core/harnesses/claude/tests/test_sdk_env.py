"""`_sdk_env` — what a model subprocess is allowed to inherit.

Run from services/:
    python -m unittest llm_core.harnesses.claude.tests.test_sdk_env -v

THE LEAK THIS PINS. The Electron host unseals every per-project secret out of the OS
keychain and injects it as a `VARIC_ORCH_*` env var — and the per-project ones are MAPS
KEYED BY PROJECT ID, so the orchestrator's own environment holds every project's
Anthropic keys, OAuth tokens, GitHub grants, Codex auth blobs and app-envs at once.
`_sdk_env` built its child env with `dict(os.environ)`, so all of it reached every Agent
SDK child: a chat turn on project A ran with project B's credentials in its environment.

The codex harness never had this bug — it builds from an allowlist
(`CODEX_ENV_PASSTHROUGH`) — so this was claude-only, which is
exactly the asymmetry that hides a defect: the same mistake was impossible on two of the
three paths, so nothing in the shared suites could catch it on the third.

AND THE NAMESPACE IS NOT THE WHOLE SET. `VOICE_TOKEN` carries no prefix and is sealed all
the same, which the first cut of this strip missed; a review caught it against the desktop
host's own code. That is why the predicate under test is `_sealed()` rather than a prefix
comparison — the next one like it gets added to a set, not to every reader.

The last class is what stops the fix going too far. A strip is only safe while the ordinary
ambient environment still arrives; the CLI needs PATH and friends, and a child that silently
loses them fails in ways that read as model problems.
"""

import asyncio
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from ..auth import ApiKey, _sdk_env, _sealed


class AnApiKeyInTheCredentialSlotTest(unittest.TestCase):
    """The cloud setup worker runs the agent on the project's METERED key.

    `run_turn`'s one credential slot is `oauth_token`, and the subscription path pops
    `ANTHROPIC_API_KEY` and puts whatever it is given into `CLAUDE_CODE_OAUTH_TOKEN` -- where
    an API key is rejected by the CLI. The TYPE selects the other path.
    """

    def test_an_api_key_becomes_anthropic_api_key_and_nothing_else_pays(self):
        with mock.patch.dict(
            os.environ,
            {'ANTHROPIC_API_KEY': 'sk-box', 'CLAUDE_CODE_OAUTH_TOKEN': 'oat-ambient', **_SEALED},
            clear=True,
        ):
            env = _sdk_env(ApiKey('sk-project'))
        self.assertEqual(env['ANTHROPIC_API_KEY'], 'sk-project')
        # Blanked, not dropped: the SDK lays this env over the parent's, so a dropped name
        # would come back with its value.
        self.assertEqual(env['CLAUDE_CODE_OAUTH_TOKEN'], '')
        for name in _SEALED:
            self.assertEqual(env[name], '')

    def test_a_box_job_token_points_the_cli_at_the_proxy(self):
        """R435: on a box the "key" is a job token good only at Varic's LLM proxy, so the
        CLI must be pointed there -- and an ambient base URL must not win."""
        with mock.patch.dict(os.environ, {'ANTHROPIC_BASE_URL': 'https://elsewhere'}, clear=True):
            env = _sdk_env(ApiKey('vjt_job', base_url='https://varic.test/llm/anthropic'))
        self.assertEqual(env['ANTHROPIC_API_KEY'], 'vjt_job')
        self.assertEqual(env['ANTHROPIC_BASE_URL'], 'https://varic.test/llm/anthropic')

    def test_a_plain_string_is_still_a_subscription_token(self):
        with mock.patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'sk-box'}, clear=True):
            env = _sdk_env('oat-project')
        self.assertEqual(env['CLAUDE_CODE_OAUTH_TOKEN'], 'oat-project')
        self.assertEqual(env['ANTHROPIC_API_KEY'], '')


#: One of each shape the host injects: a scalar secret, a per-project MAP (the worse
#: half — it is every project's, not this run's), and a non-secret of the same family.
#: The non-secret is here on purpose: the rule is the NAMESPACE, not a list of the ones
#: that happen to look dangerous today.
_SEALED = {
    'VARIC_ORCH_ANTHROPIC_KEY': 'sk-ant-scalar',
    'VARIC_ORCH_ANTHROPIC_KEYS': '{"1": "sk-ant-project-one", "2": "sk-ant-project-two"}',
    'VARIC_ORCH_OAUTH_TOKENS': '{"1": "oat-project-one"}',
    'VARIC_ORCH_GITHUB_TOKENS': '{"1": "gho-project-one"}',
    'VARIC_ORCH_CODEX_AUTH': '{"1": "{\\"tokens\\": {}}"}',
    'VARIC_ORCH_PROVIDER_KEYS': '{"1": {"openai": "sk-openai-project-one"}}',
    'VARIC_ORCH_APP_ENVS': '{"1": {"STRIPE_SECRET": "sk-live-project-one"}}',
    'VARIC_ORCH_HOST_TOKEN': 'host-token',
    'VARIC_ORCH_STORE': '/tmp/orchestrator.json',
    # NO PREFIX, and that is the point. The desktop host injects this one beside the others
    # (`apps/desktop/lib/spawnargs.js`) and its own comment puts it in the same handling
    # class — "orchestrator only, stripped from the runner" — deleting it by hand for both
    # runner children. The first cut of this strip matched the namespace and let exactly
    # this through, which is why the constant it tests is a set and not just a prefix.
    'VOICE_TOKEN': 'voice-token-secret',
}

_AMBIENT = {
    'PATH': '/usr/bin:/bin',
    'HOME': '/Users/someone',
    'LANG': 'en_US.UTF-8',
}


class SpawnedCliTestCase(unittest.TestCase):
    """What the CLI process ACTUALLY gets: the SDK's own transport spawning a stand-in CLI
    that dumps its environment. The SDK merges `options.env` over the parent's environment,
    so a test of `_sdk_env`'s return value alone passed while every sealed secret leaked."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.dump = os.path.join(self.tmp, 'env.json')
        self.cli = os.path.join(self.tmp, 'claude')
        with open(self.cli, 'w') as fh:
            fh.write(
                f'#!{sys.executable}\nimport json, os\n'
                f'json.dump(dict(os.environ), open({self.dump!r}, "w"))\n'
            )
        os.chmod(self.cli, 0o755)

    def spawned(self, ambient, build):
        """The child's env when this process's env is `ambient` and `build()` makes the
        options env -- both under the same patched environment, as in a real run."""
        from claude_agent_sdk import ClaudeAgentOptions
        from claude_agent_sdk._internal.transport.subprocess_cli import SubprocessCLITransport

        async def spawn(env):
            transport = SubprocessCLITransport(
                prompt='x', options=ClaudeAgentOptions(cli_path=self.cli, env=env)
            )
            await transport.connect()
            for _ in range(200):
                if os.path.exists(self.dump):
                    break
                await asyncio.sleep(0.025)
            await transport.close()

        parent = {**ambient, 'CLAUDE_AGENT_SDK_SKIP_VERSION_CHECK': '1'}
        with mock.patch.dict(os.environ, parent, clear=True):
            asyncio.run(spawn(build()))
        with open(self.dump) as fh:
            return json.load(fh)


class TheBoxCliHasOnlyTheJobToken(SpawnedCliTestCase):
    """Bug 10: a box agent started from a shell with a Claude login in its env sent that
    personal `Bearer sk-ant-oat...` to Varic's proxy instead of the job token. Asserted on the
    env the CLI process ACTUALLY gets -- the SDK's own transport spawning a stand-in CLI --
    because the SDK merges `options.env` over the parent's environment, and a test of
    `_sdk_env`'s return value alone passed while the login leaked."""

    def test_no_claude_login_or_session_reaches_the_cli_only_the_proxy_token(self):
        home = os.path.join(self.tmp, 'home')
        ambient = {
            **_AMBIENT,
            **_SEALED,
            'ANTHROPIC_AUTH_TOKEN': 'sk-ant-oat-personal',
            'CLAUDE_CODE_OAUTH_TOKEN': 'oat-personal',
            'ANTHROPIC_API_KEY': 'sk-ant-box',
            'ANTHROPIC_BASE_URL': 'https://api.anthropic.com',
            'CLAUDE_CONFIG_DIR': '/Users/someone/.claude',
        }
        key = ApiKey('vjt_job', base_url='https://varic.test/llm/anthropic', config_dir=home)
        env = self.spawned(ambient, lambda: _sdk_env(key))
        self.assertEqual(env['ANTHROPIC_API_KEY'], 'vjt_job')
        self.assertEqual(env['ANTHROPIC_BASE_URL'], 'https://varic.test/llm/anthropic')
        self.assertEqual(env['HOME'], home, 'the real HOME holds the personal login')
        self.assertEqual(env['CLAUDE_CONFIG_DIR'], os.path.join(home, '.claude'))
        self.assertEqual(env['PATH'], _AMBIENT['PATH'])
        credentials = {
            k: v
            for k, v in env.items()
            if v
            and (k.startswith(('ANTHROPIC_', 'CLAUDE_', 'VARIC_')) or k == 'VOICE_TOKEN')
            # The SDK's own protocol flag ("1"), set by its transport since 0.2.15x: no secret.
            and k != 'CLAUDE_CODE_SDK_READS_SESSION_STATE'
            # Varic's output cap (`budget.CEILING`): a number, no secret.
            and k != 'CLAUDE_CODE_MAX_OUTPUT_TOKENS'
        }
        self.assertEqual(
            sorted(credentials),
            [
                'ANTHROPIC_API_KEY',
                'ANTHROPIC_BASE_URL',
                'CLAUDE_AGENT_SDK_VERSION',
                'CLAUDE_CODE_ENTRYPOINT',
                'CLAUDE_CONFIG_DIR',
            ],
        )
        blob = json.dumps(env)
        for secret in ('sk-ant-oat-personal', 'oat-personal', 'sk-ant-box', 'sk-ant-project-one'):
            self.assertNotIn(secret, blob)


class SealedSecretsNeverReachTheChild(SpawnedCliTestCase):
    def test_no_orchestrator_variable_survives_into_the_child_env(self):
        env = self.spawned({**_AMBIENT, **_SEALED}, lambda: _sdk_env(oauth_token='oat-this-run'))
        leaked = sorted(k for k, v in env.items() if _sealed(k) and v)
        self.assertEqual(leaked, [], f'sealed host variables reached the child: {leaked}')

    def test_no_other_project_secret_appears_anywhere_in_the_child_env(self):
        """The names are the mechanism; the VALUES are what actually costs something.

        Asserted separately because a future refactor could rename or re-home these
        variables and still hand the same bytes over under a different key."""
        env = self.spawned({**_AMBIENT, **_SEALED}, lambda: _sdk_env(oauth_token='oat-this-run'))
        blob = '\n'.join(f'{k}={v}' for k, v in env.items())
        for secret in (
            'sk-ant-scalar',
            'sk-ant-project-one',
            'sk-ant-project-two',
            'oat-project-one',
            'gho-project-one',
            'sk-openai-project-one',
            'sk-live-project-one',
            'host-token',
            'voice-token-secret',
        ):
            self.assertNotIn(secret, blob)

    def test_the_strip_applies_to_the_api_key_mode_too(self):
        """The leak was never about which auth mode ran — both built from the same dict."""
        env = self.spawned({**_AMBIENT, **_SEALED}, lambda: _sdk_env(auth_mode='api_key'))
        self.assertEqual([k for k, v in env.items() if _sealed(k) and v], [])


class TheOrdinaryEnvironmentStillArrives(SpawnedCliTestCase):
    def test_ambient_variables_the_cli_needs_are_untouched(self):
        env = self.spawned({**_AMBIENT, **_SEALED}, lambda: _sdk_env(oauth_token='oat-this-run'))
        for name, value in _AMBIENT.items():
            self.assertEqual(env.get(name), value)

    def test_this_run_s_own_token_is_still_injected(self):
        env = self.spawned({**_AMBIENT, **_SEALED}, lambda: _sdk_env(oauth_token='oat-this-run'))
        self.assertEqual(env['CLAUDE_CODE_OAUTH_TOKEN'], 'oat-this-run')

    def test_an_ambient_api_key_still_loses_to_the_subscription(self):
        ambient = {**_AMBIENT, 'ANTHROPIC_API_KEY': 'sk-ambient'}
        env = self.spawned(ambient, lambda: _sdk_env(oauth_token='oat-this-run'))
        self.assertFalse(env.get('ANTHROPIC_API_KEY'), 'an ambient API key reached the child')


if __name__ == '__main__':
    unittest.main()


class TheSdksOwnNamesAreLeftToTheSdkTest(unittest.TestCase):
    """`CLAUDE_CODE_ENTRYPOINT` and `CLAUDE_AGENT_SDK_VERSION` are set by the Agent SDK on
    every child (`sdk-py`, its version). The blanking builders used to hand them over as
    '' whenever the PARENT had them — which is every backend started from a Claude Code
    shell — and '' overrides the SDK's value, so the CLI started with the entrypoint
    empty (measured 2026-10-17, `test_subscription_llm_env` red only there). Left out of
    the dict, the SDK's own defaults stand."""

    _PARENT = {'CLAUDE_CODE_ENTRYPOINT': 'cli', 'CLAUDE_AGENT_SDK_VERSION': '0.0.0', 'PATH': '/bin'}

    def test_the_api_key_builder_leaves_them_out(self):
        with mock.patch.dict(os.environ, self._PARENT, clear=True):
            env = _sdk_env(ApiKey('sk-project'))
        self.assertNotIn('CLAUDE_CODE_ENTRYPOINT', env)
        self.assertNotIn('CLAUDE_AGENT_SDK_VERSION', env)
        self.assertEqual(env['PATH'], '/bin')

    def test_the_sandboxed_subscription_builder_leaves_them_out(self):
        from ..auth import SubscriptionToken

        with mock.patch.dict(os.environ, self._PARENT, clear=True):
            env = _sdk_env(SubscriptionToken('oat-project', config_dir='/tmp/cfg'))
        self.assertNotIn('CLAUDE_CODE_ENTRYPOINT', env)
        self.assertNotIn('CLAUDE_AGENT_SDK_VERSION', env)
        self.assertEqual(env['CLAUDE_CODE_OAUTH_TOKEN'], 'oat-project')
        self.assertEqual(env['HOME'], '/tmp/cfg')


class TheCliAsksForNoMoreThanTheCeilingTest(unittest.TestCase):
    """Left alone CLI 2.1.314 asks for 128,000 on Sonnet 5.5 (measured 2026-12-18). Every
    builder caps it at Varic's own loops' ceiling, over whatever the parent exported."""

    def test_every_builder_caps_max_output_tokens(self):
        from ....budget import CEILING
        from ..auth import SubscriptionToken

        slots = (
            ApiKey('vjt_job', base_url='https://varic.test/llm/anthropic'),
            SubscriptionToken('oat-project', config_dir='/tmp/cfg'),
            'oat-project',
        )
        with mock.patch.dict(os.environ, {'CLAUDE_CODE_MAX_OUTPUT_TOKENS': '128000'}, clear=True):
            for slot in slots:
                with self.subTest(slot=type(slot).__name__):
                    env = _sdk_env(slot)
                    self.assertEqual(env['CLAUDE_CODE_MAX_OUTPUT_TOKENS'], str(CEILING))
        self.assertEqual(CEILING, 32_000)
