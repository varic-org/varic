"""A zero-credential project REFUSES by name — it never borrows the machine's login.

Split out of `test_runtime_dispatch.py` (930 lines, over the ceiling). The claude and the
codex halves of the same rule: the CLI must not spawn at all, the refusal converts to
BLOCKED/infra rather than falling back to another attempt, the retry ladder stops instead
of burning paid calls, and `VARIC_ALLOW_AMBIENT_AUTH=1` is the dev-only opt-in that
restores borrowing. The tests that assert routing WITH a credential are
`test_runtime_dispatch_route.py`.

No network, no real CLI. Run:
    cd services && python3 -m unittest runner.tests.test_runtime_dispatch_refusal
"""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import main  # noqa: E402
import runtime as runtime_seam  # noqa: E402

from runner.runtime.dispatch_harness import _Spy  # noqa: E402


class CredentialRefusalTest(unittest.TestCase):
    """A zero-credential project refuses on EVERY claude path — the full-tools
    agent loop included — instead of borrowing the machine's own login. The
    refusal converts to BLOCKED/infra (never a fallback to another attempt);
    VARIC_ALLOW_AMBIENT_AUTH=1 is the dev-only opt-in that restores borrowing."""

    AUTH_VARS = (
        'ANTHROPIC_API_KEY',
        'ANTHROPIC_AUTH_TOKEN',
        'CLAUDE_CODE_OAUTH_TOKEN',
        'VARIC_ALLOW_AMBIENT_AUTH',
    )

    def setUp(self):
        import tempfile

        self._saved_env = {v: os.environ.pop(v, None) for v in self.AUTH_VARS}
        self._saved = dict(runtime_seam._REGISTRY)
        self.claude = _Spy('claude', self._saved['claude'])
        runtime_seam._REGISTRY['claude'] = self.claude
        self.repo = tempfile.mkdtemp(prefix='cred-refusal-')

    def tearDown(self):
        import shutil

        runtime_seam._REGISTRY.clear()
        runtime_seam._REGISTRY.update(self._saved)
        for var, val in self._saved_env.items():
            if val is not None:
                os.environ[var] = val
        shutil.rmtree(self.repo, ignore_errors=True)

    def _git_repo(self):
        import subprocess

        r = lambda *a: subprocess.run(list(a), cwd=self.repo, capture_output=True, check=False)
        r('git', 'init', '-q')
        r('git', 'config', 'user.email', 't@t')
        r('git', 'config', 'user.name', 't')
        with open(os.path.join(self.repo, 'a.txt'), 'w') as f:
            f.write('one\n')
        r('git', 'add', '-A')
        r('git', 'commit', '-qm', 'base')

    def test_full_tools_refuses_without_a_project_credential(self):
        with self.assertRaises(main.NoProjectCredential):
            main.run_model(prompt='p', model='claude-opus-4-8', full_tools=True)
        self.assertEqual(self.claude.calls, [], 'the CLI must never spawn on a refusal')

    def test_ambient_flag_restores_dev_behaviour(self):
        os.environ['VARIC_ALLOW_AMBIENT_AUTH'] = '1'
        main.run_model(prompt='p', model='claude-opus-4-8', full_tools=True)
        self.assertEqual(len(self.claude.calls), 1)

    def test_project_credential_runs_without_the_flag(self):
        main.run_model(
            prompt='p',
            model='claude-opus-4-8',
            full_tools=True,
            extra_env={'ANTHROPIC_API_KEY': 'sk-ant-x'},
        )
        self.assertEqual(len(self.claude.calls), 1)

    def test_agent_loop_converts_the_refusal_to_blocked_infra(self):
        self._git_repo()
        res = main._run_worker(
            {'id': 'T-C1', 'raw_markdown': 'x'},
            'ctx',
            self.repo,
            'http://localhost:9',
            'tok',
            None,
            'claude-sonnet-4-6',
        )
        self.assertEqual(res.status, 'BLOCKED')
        self.assertEqual(res.error_kind, 'infra')
        self.assertIn('no Claude credential', res.notes)
        self.assertEqual(self.claude.calls, [])

    def test_retry_ladder_converts_the_refusal_and_stops(self):
        from unittest import mock

        self._git_repo()
        ticket = {'id': 'T-C2', 'raw_markdown': 'edit a.txt'}
        agent_block = main.WorkerResult(
            ticket=ticket,
            status='BLOCKED',
            files=[],
            notes='no changes produced',
            error_kind='agent',
            error_message='no changes produced',
        )
        # Retry-1 (agent loop) blocks like the first attempt did; the forced
        # fast-path then hits the real run_model, which refuses. The ladder must
        # return the refusal — never continue past it on borrowed ambient auth.
        with (
            mock.patch.object(main, '_run_worker', return_value=agent_block),
            mock.patch.object(main, '_relevant_files', return_value=[('a.txt', [1])]),
        ):
            out = main._retry_blocked_ticket(
                agent_block,
                ticket,
                'ctx',
                self.repo,
                'http://localhost:9',
                'tok',
                {},
                'claude-sonnet-4-6',
                'claude-sonnet-4-6',
            )
        self.assertEqual(out.status, 'BLOCKED')
        self.assertEqual(out.error_kind, 'infra')
        self.assertIn('no Claude credential', out.notes)
        self.assertEqual(self.claude.calls, [], 'no attempt may spawn without a credential')


class CodexCredentialRefusalTest(unittest.TestCase):
    """The codex twin of CredentialRefusalTest: no OpenAI credential → refuse
    BEFORE the spawn. Review stages are advisory (an exception yields no
    findings), so an unauthenticated spawn would let a cross-vendor harness
    ship unreviewed with only a log line."""

    def setUp(self):
        os.environ.pop('VARIC_ALLOW_AMBIENT_AUTH', None)
        self._saved = dict(runtime_seam._REGISTRY)
        self.codex = _Spy('codex', self._saved['codex'])
        runtime_seam._REGISTRY['codex'] = self.codex

    def tearDown(self):
        runtime_seam._REGISTRY.clear()
        runtime_seam._REGISTRY.update(self._saved)
        os.environ.pop('VARIC_ALLOW_AMBIENT_AUTH', None)

    def test_no_openai_credential_refuses_before_the_spawn(self):
        for creds in (None, {}, {'provider_keys': {'google': 'k-other'}}):
            with self.assertRaises(main.NoProjectCredential) as ctx:
                main.run_model(prompt='p', model='gpt-5.6-sol', creds=creds)
            self.assertIn('OpenAI', str(ctx.exception))
        self.assertEqual(self.codex.calls, [], 'the CLI must never spawn on a refusal')

    def test_either_credential_shape_runs(self):
        # cloud API key
        main.run_model(prompt='p', model='gpt-5.6-sol', creds={'provider_keys': {'openai': 'sk-o'}})
        # desktop ChatGPT subscription blob
        main.run_model(
            prompt='p', model='gpt-5.6-sol', creds={'codex_auth': '{"auth_mode":"chatgpt"}'}
        )
        self.assertEqual(len(self.codex.calls), 2)

    def test_ambient_opt_in_restores_dev_behaviour(self):
        os.environ['VARIC_ALLOW_AMBIENT_AUTH'] = '1'
        main.run_model(prompt='p', model='gpt-5.6-sol', creds=None)
        self.assertEqual(len(self.codex.calls), 1)


if __name__ == '__main__':
    unittest.main()
