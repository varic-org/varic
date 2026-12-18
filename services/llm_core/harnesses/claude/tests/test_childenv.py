"""The CLI of an allowlisted credential is started with exactly its allowlist, by name.

`_sdk_env` can only blank what this process holds (the SDK lays `options.env` over the
parent's environment), and the SDK's `claude -v` probe is started with all of it. So the
transport is ours for those credentials (`childenv`): pinned here on the real SDK transport
class and the real launcher, with `/usr/bin/env` standing in for the CLI. The three ways the
desktop backend starts a turn are pinned end to end in
`services/backend/devtools/tests/test_subscription_llm_env.py`.

Run from services/:
    python -m unittest llm_core.harnesses.claude.tests.test_childenv -v
"""

import asyncio
import os
import subprocess
import unittest
from unittest import mock

from .. import childenv, turnkit
from ..auth import ApiKey, SubscriptionToken

SERVER = {
    'VARIC_HOST_TOKEN': 'the-apps-own-token',
    'VARIC_INSTALL_SECRET': 'the-install-secret',
    'DJANGO_SETTINGS_MODULE': 'config.settings_desktop',
    'ANTHROPIC_API_KEY': 'sk-ant-AMBIENT',
    'PATH': '/usr/bin:/bin',
    'HOME': '/Users/someone',
}


def _options(credential):
    return turnkit.options(
        turnkit.Turn(4, 'cap', None, None),
        system='s',
        model='m',
        max_turns=4,
        project_root='/tmp',
        tools=[],
        oauth_token=credential,
    )


class TheChildGetsExactlyItsAllowlist(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, SERVER, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def started_with(self, credential):
        """The names `/usr/bin/env` sees when started as the transport starts the CLI."""
        options = _options(credential)
        transport = childenv.transport(options, credential)
        argv = transport._build_command()
        at = argv.index(credential.cli_path)
        # What the SDK hands `open_process`: this process's environment under `options.env`.
        merged = {**os.environ, 'CLAUDE_CODE_ENTRYPOINT': 'sdk-py', **options.env, 'PWD': '/tmp'}
        out = subprocess.run(
            [*argv[:at], '/usr/bin/env'], env=merged, capture_output=True, text=True, check=True
        )
        return transport, {line.split('=', 1)[0] for line in out.stdout.splitlines() if line}

    def test_a_subscription_token_with_its_own_home(self):
        credential = SubscriptionToken(
            'sk-ant-oat01-FAKE', config_dir='/tmp/h', cli_path='/x/claude'
        )
        _transport, names = self.started_with(credential)
        self.assertEqual(
            names,
            {'CLAUDE_CODE_OAUTH_TOKEN', 'CLAUDE_CONFIG_DIR', 'HOME', 'PATH', 'PWD',
             'CLAUDE_CODE_ENTRYPOINT', 'CLAUDE_CODE_MAX_OUTPUT_TOKENS'},
        )  # fmt: skip

    def test_an_api_key(self):
        credential = ApiKey('sk-ant-api03-FAKE', config_dir='/tmp/h', cli_path='/x/claude')
        _transport, names = self.started_with(credential)
        self.assertEqual(
            names,
            {'ANTHROPIC_API_KEY', 'CLAUDE_CONFIG_DIR', 'HOME', 'PATH', 'PWD',
             'CLAUDE_CODE_ENTRYPOINT', 'CLAUDE_CODE_MAX_OUTPUT_TOKENS'},
        )  # fmt: skip

    def test_the_version_probe_which_inherits_everything_is_not_run(self):
        credential = SubscriptionToken(
            'sk-ant-oat01-FAKE', config_dir='/tmp/h', cli_path='/x/claude'
        )
        transport, _names = self.started_with(credential)
        with mock.patch('anyio.open_process') as spawned:
            asyncio.run(transport._check_claude_version())
        spawned.assert_not_called()

    def test_a_plain_token_keeps_the_sdks_own_transport(self):
        self.assertIsNone(childenv.transport(_options('sk-ant-oat01-FAKE'), 'sk-ant-oat01-FAKE'))


if __name__ == '__main__':
    unittest.main()
