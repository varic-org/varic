"""The CLI's environment, exactly: what `_sdk_env` kept for it and nothing else, by NAME.

`options.env` cannot say that on its own. The Agent SDK's transport starts the CLI twice,
and neither start is `options.env`:

  * `claude -v`, to check the version, with no `env=` at all -- THIS PROCESS'S WHOLE
    ENVIRONMENT, values included. For the desktop backend that was the app's host token and
    the install secret, handed to the model's CLI before every turn.
  * the turn itself, with `{**os.environ, **options.env}` -- so a name can be overridden
    with '' (which is all `_sdk_env` could do) and never left out.

So for a credential whose environment is an allowlist (`ApiKey`, a `SubscriptionToken` with
its own home) the transport is ours: the probe is not run, and the turn's command is this
file, run as a program, which keeps the named variables and `exec`s the CLI in what is
left. Same pid, same pipes; the CLI and everything it starts have never held the rest.

A plain token (the orchestrator's callers) keeps the SDK's own transport, unchanged.
"""

import os
import sys

#: What the SDK's transport adds after `options.env`.
SDK_NAMES = ('CLAUDE_CODE_ENTRYPOINT', 'CLAUDE_AGENT_SDK_VERSION', 'PWD')


def allowlisted(credential) -> bool:
    from .auth import ApiKey

    return isinstance(credential, ApiKey) or bool(getattr(credential, 'config_dir', ''))


def transport(options, credential):
    """The transport for `ClaudeSDKClient(options, transport=...)`; None is the SDK's own."""
    if not allowlisted(credential):
        return None
    from claude_agent_sdk._internal.transport.subprocess_cli import SubprocessCLITransport

    keep = ','.join(sorted({k for k, v in options.env.items() if v} | set(SDK_NAMES)))

    class ExactEnv(SubprocessCLITransport):
        def _build_command(self):
            return [sys.executable, '-I', '-S', __file__, keep, *super()._build_command()]

        async def _check_claude_version(self):
            return None

    async def no_prompt():
        return
        yield {}

    return ExactEnv(prompt=no_prompt(), options=options)


if __name__ == '__main__':
    _keep = set(sys.argv[1].split(','))
    os.execve(sys.argv[2], sys.argv[2:], {k: v for k, v in os.environ.items() if k in _keep})
