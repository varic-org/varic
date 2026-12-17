"""CodexRunner: the frozen Runner contract, and who gets dispatched onto it.

The signature-parity test is the load-bearing one — _LoggedRunner/_pick_arg read
HARDCODED positional indices and tape.py forwards the first 8/3 args positionally,
so "the signatures match _AgentSDKRunner byte-for-byte" must be a failing test,
not a comment.

Run from services/:
    python3 -m unittest llm_core.harnesses.codex.tests.test_codex_runner_contract -v
"""

import inspect
import os
import types
import unittest

from llm_core import agent_sdk
from llm_core.harnesses.codex.runner import CodexRunner
from llm_core.harnesses.codex.tests.codex_runner_harness import FakeProject


class SignatureParityTest(unittest.TestCase):
    """The frozen-contract rule, executable: names, order, kinds AND defaults
    equal _AgentSDKRunner's exactly. A drift here silently mis-binds callbacks
    (_LoggedRunner forwards *args positionally) — it must fail loudly instead."""

    def _assert_same(self, ours, theirs):
        # agent_sdk.CLAUDE_ONLY_RUN_TURN_PARAMS is the ONE documented exception, and it is
        # trailing: a parameter that carries an in-process Python tool cannot be honoured by
        # a runner that drives a vendor CLI, and a parameter accepted-and-ignored would be
        # the silent false claim this whole seam exists to prevent. Everything else — names,
        # order, kinds, defaults — still has to match exactly, and the excluded names are
        # re-asserted as genuinely unaccepted below.
        expected = [p for p in theirs.parameters if p not in agent_sdk.CLAUDE_ONLY_RUN_TURN_PARAMS]
        self.assertEqual(list(ours.parameters), expected)
        for name in expected:
            self.assertEqual(ours.parameters[name].kind, theirs.parameters[name].kind, name)
            self.assertEqual(ours.parameters[name].default, theirs.parameters[name].default, name)

    def test_run_turn_signature_is_byte_identical(self):
        self._assert_same(
            inspect.signature(CodexRunner.run_turn),
            inspect.signature(agent_sdk._AgentSDKRunner.run_turn),
        )

    def test_the_claude_only_parameters_are_LOUDLY_unaccepted_here(self):
        """The other half of the exception: not merely absent, but a TypeError. A runner
        that silently swallowed `diff_context` would run a review with no diff."""
        params = inspect.signature(CodexRunner.run_turn).parameters
        for name in agent_sdk.CLAUDE_ONLY_RUN_TURN_PARAMS:
            self.assertNotIn(name, params)
            self.assertFalse(
                any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()), name
            )

    def test_run_completion_signature_is_byte_identical(self):
        self._assert_same(
            inspect.signature(CodexRunner.run_completion),
            inspect.signature(agent_sdk._AgentSDKRunner.run_completion),
        )


class DispatchTest(unittest.TestCase):
    """get_runner routing. Unwrapped through _LoggedRunner (no VARIC_TAPE_MODE in
    this suite, so there is no tape layer to peel)."""

    def _inner(self, runner):
        self.assertIsInstance(runner, agent_sdk._LoggedRunner)
        return runner._inner

    def test_codex_model_dispatches_to_codex_runner_bound_to_the_project(self):
        project = FakeProject()
        inner = self._inner(agent_sdk.get_runner(project=project, model='gpt-6.1-terra'))
        self.assertIsInstance(inner, CodexRunner)
        self.assertIs(inner._project, project)

    def test_the_chat_pipes_opt_in_actually_REACHES_this_runner(self):
        """D3: the runaway stop's `cap_notice` is gated on this flag, so a flag get_runner
        never forwards is a notice that never fires in production — the exact shape of the
        C4 defect one file over (a channel wired to nothing)."""
        chat = agent_sdk.get_runner(model='gpt-6.1-terra', tool_results=True)
        self.assertTrue(self._inner(chat)._tool_results)
        # ...and every non-chat consumer keeps the byte-identical stream it had.
        self.assertFalse(self._inner(agent_sdk.get_runner(model='gpt-6.1-terra'))._tool_results)

    def test_no_arguments_keeps_todays_exact_behaviour(self):
        self.assertIsInstance(self._inner(agent_sdk.get_runner()), agent_sdk._AgentSDKRunner)

    def test_claude_model_keeps_the_agent_sdk_runner(self):
        self.assertIsInstance(
            self._inner(agent_sdk.get_runner(model='claude-sonnet-5-5')), agent_sdk._AgentSDKRunner
        )

    def test_an_unadapted_dialect_refuses_instead_of_borrowing_the_claude_sdk(self):
        """The else-branch used to mean "not codex → Claude Agent SDK". For a
        dialect with no adapter that is a silent wrong-vendor run: the model
        would execute on Anthropic's runner, on the project's Anthropic
        credential, and report success. Refuse by name instead.

        The case uses a dialect no adapter claims, which is what it was always
        about."""
        # P1 moved dispatch into llm_core, which reads its OWN generated sibling
        # (byte-identical, four trees in lockstep) — patch the copy the code reads.
        from llm_core import model_catalog_gen as cat

        saved = {k: getattr(cat, k) for k in ('MODEL_CATALOG', '_BY_ID', 'SELECTABLE')}
        row = {
            'id': 'sst-test-1',
            'name': 'SST Test',
            'provider': 'sst',
            'dialect': 'sstlang',
            'capabilities': [],
            'context_window': 100000,
            'aliases': [],
            'selectable': True,
            'auxiliary': False,
            'tier': 'best',
        }
        rows = list(cat.MODEL_CATALOG) + [row]
        cat.MODEL_CATALOG, cat._BY_ID = rows, {m['id']: m for m in rows}
        cat.SELECTABLE = [m for m in rows if m['selectable']]
        try:
            with self.assertRaises(ValueError) as ctx:
                agent_sdk.get_runner(model='sst-test-1')
            self.assertIn('sstlang', str(ctx.exception))
        finally:
            for k, v in saved.items():
                setattr(cat, k, v)

    def test_a_gemini_id_is_refused_here_never_run_on_the_claude_sdk(self):
        """Gemini's dialect is `pi`: tickets run it on the runner, chat and setup on Varic's
        own HTTP loop. This seam has no adapter for it and must say so, not borrow Claude."""
        with self.assertRaises(ValueError) as ctx:
            agent_sdk.get_runner(project=FakeProject(), model='gemini-4-hydrogen')
        self.assertIn("'pi'", str(ctx.exception))

    def test_runner_factory_wins_regardless_of_model(self):
        fake = object()
        agent_sdk.set_runner_factory(lambda: fake)
        try:
            inner = self._inner(agent_sdk.get_runner(project=FakeProject(), model='gpt-6.1-terra'))
            self.assertIs(inner, fake)
        finally:
            agent_sdk.set_runner_factory(None)


if __name__ == '__main__':
    unittest.main()


class ApiKeyAuthTest(unittest.TestCase):
    """A plain OpenAI API key is a first-class codex credential (E2E finding,
    2026-09-05): the same provider_keys entry that drives cloud and the owned loop
    must drive the local codex CLI stages — the jail's auth.json speaks
    {"OPENAI_API_KEY": ...} and the pinned CLI runs on it (real-run proven)."""

    def test_provider_keys_openai_becomes_the_auth_blob(self):
        import json as _json

        from llm_core.harnesses.codex.runner import CodexRunner

        r = CodexRunner(project=types.SimpleNamespace(provider_keys={'openai': 'sk-e2e'}))
        blob = r._resolve_auth()
        self.assertEqual(_json.loads(blob), {'OPENAI_API_KEY': 'sk-e2e'})

    def test_codex_auth_blob_still_wins_over_the_key(self):
        from llm_core.harnesses.codex.runner import CodexRunner

        r = CodexRunner(
            project=types.SimpleNamespace(codex_auth='{"tokens": 1}', provider_keys={'openai': 'k'})
        )
        self.assertEqual(r._resolve_auth(), '{"tokens": 1}')

    def test_no_credential_still_refuses_by_name(self):
        from llm_core import agent_sdk as sdk
        from llm_core.harnesses.codex.runner import CodexRunner

        r = CodexRunner(project=types.SimpleNamespace(provider_keys={}))
        prev = os.environ.pop('VARIC_ALLOW_AMBIENT_AUTH', None)
        try:
            with self.assertRaises(sdk.NoProjectCredential):
                r._resolve_auth()
        finally:
            if prev is not None:
                os.environ['VARIC_ALLOW_AMBIENT_AUTH'] = prev
