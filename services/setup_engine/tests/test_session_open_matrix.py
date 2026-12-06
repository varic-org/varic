"""A setup conversation opens on the runner its model needs, for all five AIs a project can
choose (ANY_MODEL_PLAN slices 6, 10): Claude in-process, ChatGPT on codex, Gemini and
the user's own server on Varic's own loop over the wire its connect found — and no model at all
is refused by name, never opened on Claude.

Each runner is handed that vendor's credential and nothing else. The server turn is driven
against a fake server that answers both wires, so a wrong first guess would show at the wire.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_session_open_matrix -v
"""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from credentials_core.checks.fake_servers_harness import FakeServer, serving
from llm_core.catalog import model_catalog_gen as catalog
from llm_core.harnesses.claude.session import ClaudeSession
from llm_core.harnesses.codex.runner import CodexRunner
from setup_engine import session_open
from setup_engine.llm import NO_MODEL, PlannerUnavailable
from setup_engine.owned_runner import OwnedRunner
from setup_engine.runner_session import RunnerSession

SERVER_KEY = 'zz-own-server-key'
SERVER = {'base_url': 'http://127.0.0.1:11434', 'token': SERVER_KEY, 'execution_mode': 'local'}
KEYS = {'openai': 'sk-own-openai', 'google': 'own-gemini'}
GATEWAY = 'openrouter/anthropic/claude-sonnet-4.5'
PATHS = {'chat-completions': '/v1/chat/completions', 'messages': '/v1/messages'}


class _Shell:
    def tools(self):
        return [{'name': 'run', 'description': 'run', 'input_schema': {'type': 'object'}}]

    def call(self, name, args):
        return 'exit 0', False


def _open(model, **kw):
    return session_open.open_session(
        model=model, project_root=tempfile.mkdtemp(), oauth_token=kw.pop('oauth', ''),
        shell=_Shell(), on_status=None, on_round=None, on_tool=None, **kw,
    )  # fmt: skip


class EverySetupModelOpensOnItsOwnRunner(unittest.TestCase):
    def test_claude_opens_in_process(self):
        model = catalog.model_for_tier('mid', 'anthropic')
        session = _open(model, oauth='sk-ant-oat-own')
        self.assertIsInstance(session, ClaudeSession)

    def test_chatgpt_opens_on_codex_with_its_own_key_only(self):
        model = catalog.model_for_tier('mid', 'openai')
        session = _open(model, provider_keys={'openai': KEYS['openai']})
        self.assertIsInstance(session, RunnerSession)
        runner = session._runner_for(model)
        inner = getattr(runner, '_inner', runner)
        self.assertIsInstance(inner, CodexRunner)
        self.assertEqual(inner._project.provider_keys, {'openai': KEYS['openai']})

    def test_gemini_opens_on_varics_own_loop_with_the_google_key_only(self):
        model = catalog.model_for_tier('mid', 'google')
        session = _open(model, provider_keys=dict(KEYS))
        self.assertIsInstance(session, RunnerSession)
        runner = session._runner_for(model)
        self.assertIsInstance(runner, OwnedRunner)
        self.assertEqual((runner.provider, runner.key), ('google', KEYS['google']))
        self.assertEqual(runner._target(), (None, KEYS['google']))

    def test_gemini_on_a_box_spends_its_job_token_at_the_relay(self):
        from llm_core.providers import base

        self.addCleanup(base.allow_relays, dict(base._RELAYS))
        model = catalog.model_for_tier('mid', 'google')
        relay = 'https://varic.test/llm/google/v1beta'
        session = _open(model, provider_keys={'google': 'vjt_job'}, base_urls={'google': relay})
        runner = session._runner_for(model)
        self.assertEqual(runner._target(), ('https://varic.test/llm/google', 'vjt_job'))
        self.assertEqual(
            base.pass_route('google', 'vjt_job', 'https://varic.test/llm/google'),
            'https://varic.test/llm/google',
        )

    def test_an_openrouter_model_runs_on_varics_own_loop_on_the_openrouter_key(self):
        from llm_core.providers.tests.vendor_stub_harness import ANSWER, VendorStub

        root = tempfile.mkdtemp()
        with open(os.path.join(root, 'README.md'), 'w') as f:
            f.write('hello from the folder\n')
        session = _open(GATEWAY, provider_keys={**KEYS, 'openrouter': 'sk-or-own'})
        runner = session._runner_for(GATEWAY)
        self.assertIsInstance(runner, OwnedRunner)
        self.assertEqual((runner.provider, runner.key), ('openrouter', 'sk-or-own'))
        with (
            VendorStub() as stub,
            mock.patch.dict(os.environ, {'VARIC_OPENROUTER_BASE_URL': stub.url}),
        ):
            out = runner.run_turn('What is here?', 'SYSTEM', GATEWAY, root, 5, 'cap', sources=_Shell())  # fmt: skip
        self.assertEqual(out.text, ANSWER + 'hello from the folder')
        self.assertEqual(
            {(s['wire'], s['key'], s['model']) for s in stub.seen},
            {('chat-completions', 'sk-or-own', 'anthropic/claude-sonnet-4.5')},
        )

    def test_on_a_box_it_spends_its_job_token_at_the_relay_and_nowhere_else(self):
        from llm_core.providers import base
        from llm_core.providers.tests.vendor_stub_harness import VendorStub

        self.addCleanup(base.allow_relays, dict(base._RELAYS))
        with VendorStub() as stub:
            relay = f'{stub.url}/llm/openrouter/v1'
            session = _open(
                GATEWAY, provider_keys={'openrouter': 'vjt_job'}, base_urls={'openrouter': relay}
            )
            runner = session._runner_for(GATEWAY)
            self.assertEqual(runner._target(), (f'{stub.url}/llm/openrouter', 'vjt_job'))
            self.assertEqual(
                base.pass_route('openrouter', 'vjt_job', f'{stub.url}/llm/openrouter'),
                f'{stub.url}/llm/openrouter',
            )

    def test_a_chatgpt_sign_in_opens_codex_on_the_sign_in_and_no_key(self):
        model = catalog.model_for_tier('mid', 'openai')
        session = _open(model, codex_auth='{"tokens": {"access_token": "own"}}')
        runner = session._runner_for(model)
        inner = getattr(runner, '_inner', runner)
        self.assertIsInstance(inner, CodexRunner)
        self.assertEqual(inner._project.codex_auth, '{"tokens": {"access_token": "own"}}')
        self.assertEqual(inner._project.provider_keys, {})

    def test_a_server_model_opens_on_varics_own_loop_on_the_connects_wire(self):
        root = tempfile.mkdtemp()
        with open(os.path.join(root, 'package.json'), 'w') as f:
            f.write('{}')
        for wire in ('chat-completions', 'messages'):
            with self.subTest(wire=wire):
                endpoint = {**SERVER, 'wire': wire}
                session = _open('endpoint/qwen3:8b', endpoint=endpoint)
                self.assertIsInstance(session, RunnerSession)
                runner = session._runner_for('endpoint/qwen3:8b')
                self.assertIsInstance(runner, OwnedRunner)
                self.assertEqual(runner.endpoint, endpoint)
                fake = FakeServer(models=('qwen3:8b',), key=SERVER_KEY)
                with serving(fake):
                    out = runner.run_turn('Reply with one word: ready', 'SYSTEM',
                                          'endpoint/qwen3:8b', root, 5, 'cap', sources=_Shell())  # fmt: skip
                self.assertEqual(out.text.strip().lower().rstrip('.'), 'ready')
                posted = {p for m, p in fake.seen if m == 'POST'}
                self.assertEqual(posted, {PATHS[wire]}, fake.seen)

    def test_no_model_is_refused_by_name_never_opened_on_claude(self):
        for model in ('', None):
            with self.subTest(model=model):
                with self.assertRaises(PlannerUnavailable) as caught:
                    _open(model)
                self.assertEqual(str(caught.exception), NO_MODEL)
                self.assertNotIn('Claude', NO_MODEL)


if __name__ == '__main__':
    unittest.main()
