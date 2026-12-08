"""The three FORMER dispatch-bypass call sites, pinned per-site.

_claude_resolve_file, _rebase_with_review_model and the legacy RUN_COMMAND session
(_legacy_orchestrator_run) each used to call _rt_claude.RUNTIME.run directly.
Latent while RUNNABLE_RUNTIMES blocked GPT harnesses; the moment that gate
widened, _rebase_with_review_model would have spawned `claude --model gpt-…` WITH the
project's Anthropic env applied — the "codex means codex" security hole. Each
site now goes through run_model, and each test class proves BOTH
directions for its site:
  (a) a gpt-* model reaches the codex adapter (never _rt_claude), with the
      Anthropic credential stripped from its env;
  (b) a claude model still reaches _rt_claude with UNCHANGED arguments — the
      dispatch layer resolves to the same adapter, same kwargs, so claude
      behaviour is byte-identical.

No network, no real CLI. Run:
    python3 -m unittest runner.tests.test_dispatch_sites
"""

import inspect
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import main  # noqa: E402
import runtime as runtime_seam  # noqa: E402


class _SiteSpy:
    """Stands in for a registered runtime and records what run_model handed it.

    Binds every call against the REAL adapter's signature AND carries its REAL
    profile (the runtime_dispatch_harness precedent): a **kwargs spy would swallow
    seam drift, and a profile stub declaring only an id gets refused by run_model's
    capability gate where the real runtime would have run. Returns a
    RuntimeResult-shaped stub because these sites, unlike the façade tests, READ
    the result (`res.text`)."""

    def __init__(self, rid, runtime, text=''):
        real_run = runtime.run
        self.profile = runtime.profile
        self._sig = inspect.signature(real_run)
        self.calls = []
        result = types.SimpleNamespace(
            text=text,
            lines=[text],
            exit_code=0,
            usage={},
            turns=None,
            cost_usd=None,
            status='ok',
            error_kind='',
            error_message='',
        )

        def run(**kwargs):
            self._sig.bind(**kwargs)  # raises exactly as the real adapter would
            self.calls.append(kwargs)
            return result

        run.__signature__ = self._sig
        self.run = run
        # The stream readers are the real adapter's: only the subprocess is faked.
        self.assistant_text = runtime.assistant_text
        self.metrics = runtime.metrics
        self.classify_stream_failure = runtime.classify_stream_failure


class _SiteDispatchCase(unittest.TestCase):
    """Registry spy-swap shared by the three per-site classes."""

    claude_text = ''
    codex_text = ''

    def setUp(self):
        self._saved = dict(runtime_seam._REGISTRY)
        self.claude = _SiteSpy('claude', self._saved['claude'], text=self.claude_text)
        self.codex = _SiteSpy('codex', self._saved['codex'], text=self.codex_text)
        runtime_seam._REGISTRY['claude'] = self.claude
        runtime_seam._REGISTRY['codex'] = self.codex

    def tearDown(self):
        runtime_seam._REGISTRY.clear()
        runtime_seam._REGISTRY.update(self._saved)


CREDS = {'provider_keys': {'openai': 'sk-openai-PROJECT'}}


class ConflictResolverDispatchTest(_SiteDispatchCase):
    """Site 1: the streams conflict-resolver (_claude_resolve_file)."""

    claude_text = '===RESOLVED===\nok\n===CONFIDENCE===\nclean because\n'
    codex_text = '===RESOLVED===\nok\n===CONFIDENCE===\nclean because\n'

    ENV = {'HOME': '/h', 'NO_COLOR': '1', 'ANTHROPIC_API_KEY': 'sk-ant-SECRET'}

    def _resolve(self, **kw):
        return main._claude_resolve_file(
            dict(self.ENV), 'stream-x', 'main', 'a.py', 'base', 'tgt', 'conf', '', **kw
        )

    def test_gpt_model_reaches_codex_not_claude(self):
        self._resolve(creds=CREDS, model='gpt-5.6-sol')
        self.assertEqual(len(self.codex.calls), 1)
        self.assertEqual(len(self.claude.calls), 0)
        env = self.codex.calls[0]['env']
        self.assertNotIn('ANTHROPIC_API_KEY', env)
        self.assertNotIn('OPENAI_API_KEY', env)  # codex key rides auth.json, never env

    def test_a_non_claude_model_is_actually_GIVEN_the_prompt(self):
        """Dispatch was converted; the PROMPT DELIVERY was not. `claude -p` reads its
        prompt from stdin, which is why this site passes prompt=None + stdin_input —
        but codex takes it on argv and would spawn with an EMPTY prompt,
        then have this parser read the resulting non-answer as 'needs your choice'."""
        self._resolve(creds=CREDS, model='gpt-5.6-sol')
        call = self.codex.calls[0]
        self.assertTrue(
            (call['prompt'] or '').startswith('You are resolving a code merge'),
            'the conflict prompt never reached the child',
        )
        self.assertIsNone(
            call.get('stdin_input'),
            'and it must not ALSO ride stdin — codex appends piped stdin to the prompt '
            'as a <stdin> block, so the whole conflict would be sent twice',
        )

    def test_claude_model_reaches_claude_with_no_tools(self):
        self._resolve(creds=CREDS, model='claude-sonnet-4-6')
        self.assertEqual(len(self.claude.calls), 1)
        self.assertEqual(len(self.codex.calls), 0)
        call = self.claude.calls[0]
        # stdin prompt, CLI-default output, no permission skip, no tools, 180s, capture.
        self.assertEqual(call['model'], 'claude-sonnet-4-6')
        self.assertIsNone(call['prompt'])
        self.assertTrue(call['stdin_input'].startswith('You are resolving a code merge'))
        self.assertIsNone(call['output'])
        self.assertIs(call['skip_permissions'], False)
        self.assertEqual(call['timeout'], 180)
        self.assertIs(call['stream'], False)
        self.assertIsNone(call['cwd'])
        self.assertEqual(call['tools'], '')
        self.assertNotIn('ambient_flag', call)
        # Env passes through (full_tools shape — no HOME jail), own credential kept.
        self.assertEqual(call['env']['HOME'], '/h')
        self.assertEqual(call['env']['ANTHROPIC_API_KEY'], 'sk-ant-SECRET')

    def test_result_still_feeds_the_resolution_parser(self):
        out = self._resolve(creds=CREDS, model='claude-sonnet-4-6')
        self.assertEqual(out['confidence'], 'clean')


class RebaseEscalationDispatchTest(_SiteDispatchCase):
    """Site 2: the merge-conflict escalation — its model comes off the HARNESS."""

    claude_text = 'REBASED_CLEAN'
    codex_text = 'REBASED_CLEAN'

    def _rebase(self, **kw):
        return main._rebase_with_review_model(
            {'id': 'T-1'},
            'tkt-branch',
            'run-branch',
            '/tmp/wt',
            'https://api.example',
            'tok',
            extra_env={'ANTHROPIC_API_KEY': 'sk-ant-SECRET'},
            **kw,
        )

    def test_gpt_escalation_model_reaches_codex_not_claude(self):
        ok = self._rebase(model='gpt-5.6-sol', creds=CREDS)
        self.assertTrue(ok)
        self.assertEqual(len(self.codex.calls), 1)
        self.assertEqual(len(self.claude.calls), 0)
        env = self.codex.calls[0]['env']
        # THE hole this conversion closes: the ticket flow's env carries the
        # project's Anthropic credential, and it must never reach a codex child.
        self.assertNotIn('ANTHROPIC_API_KEY', env)
        self.assertNotIn('CLAUDE_CODE_OAUTH_TOKEN', env)

    def test_claude_model_reaches_claude_with_unchanged_arguments(self):
        ok = self._rebase(model='claude-sonnet-4-6', creds=CREDS)
        self.assertTrue(ok)
        self.assertEqual(len(self.claude.calls), 1)
        self.assertEqual(len(self.codex.calls), 0)
        call = self.claude.calls[0]
        # The old direct call passed exactly prompt/model/env/cwd. Since #942 the site
        # also hands run_model the harness's `effort` (None here: no harness), which
        # run_model forwards because it was passed explicitly. Nothing else may appear.
        self.assertEqual(set(call), {'prompt', 'model', 'env', 'cwd', 'effort'})
        self.assertIsNone(call['effort'])
        self.assertEqual(call['model'], 'claude-sonnet-4-6')
        self.assertEqual(call['cwd'], '/tmp/wt')
        self.assertIn('git rebase run-branch', call['prompt'])
        env = call['env']
        self.assertEqual(env['DEVTOOLS_URL'], 'https://api.example')
        self.assertEqual(env['VARIC_RUNNER_TOKEN'], 'tok')
        self.assertEqual(env['ANTHROPIC_API_KEY'], 'sk-ant-SECRET')


class LegacyOrchestratorDispatchTest(_SiteDispatchCase):
    """Site 3: the legacy VARIC_ORCHESTRATOR=llm RUN_COMMAND session."""

    ENV = {
        'HOME': '/h',
        'DEVTOOLS_URL': 'https://api.example',
        'VARIC_RUNNER_TOKEN': 'tok',
        'ANTHROPIC_API_KEY': 'sk-ant-SECRET',
    }

    def test_gpt_model_reaches_codex_not_claude(self):
        main._legacy_orchestrator_run(
            '/run-tickets-server-v2 T-1', dict(self.ENV), '/tmp/wt', CREDS, model='gpt-5.6-sol'
        )
        self.assertEqual(len(self.codex.calls), 1)
        self.assertEqual(len(self.claude.calls), 0)
        env = self.codex.calls[0]['env']
        self.assertNotIn('ANTHROPIC_API_KEY', env)
        # The caller-assembled run env still reaches the child (full_tools shape).
        self.assertEqual(env['DEVTOOLS_URL'], 'https://api.example')

    def test_a_claude_model_reaches_claude_with_unchanged_arguments(self):
        res = main._legacy_orchestrator_run(
            '/run-tickets-server-v2 T-1', dict(self.ENV), '/tmp/wt', None, 'claude-sonnet-4-6'
        )
        self.assertEqual(len(self.claude.calls), 1)
        self.assertEqual(len(self.codex.calls), 0)
        call = self.claude.calls[0]
        # Old direct call: prompt/model/env/cwd only.
        self.assertEqual(set(call), {'prompt', 'model', 'env', 'cwd'})
        self.assertEqual(call['model'], 'claude-sonnet-4-6')
        self.assertEqual(call['prompt'], '/run-tickets-server-v2 T-1')
        self.assertEqual(call['cwd'], '/tmp/wt')
        self.assertEqual(call['env']['ANTHROPIC_API_KEY'], 'sk-ant-SECRET')
        # The caller reads exit_code + text off the result — shape preserved.
        self.assertEqual(res.exit_code, 0)


_OPS_TEXT = '###EDIT### a.txt\n###OLD###\none\n###NEW###\ntwo\n###ENDFILE###'


class FastPathDispatchTest(_SiteDispatchCase):
    """Site 4: the one-shot fast path — dispatch-converted AND parse-converted.

    The dispatch alone was not enough: a codex one-shot's output is
    item.completed/agent_message JSONL, which the Claude stream-json regex reads
    as empty — a full one-shot spent, then always discarded, logged as $0.0000."""

    # Compact separators: the claude fast-path regex matches the CLI's compact
    # stream-json (`"type":"text","text":"…"`), never pretty-printed JSON.
    claude_text = json.dumps(
        {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': _OPS_TEXT}]}},
        separators=(',', ':'),
    )
    codex_text = json.dumps(
        {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': _OPS_TEXT}},
        separators=(',', ':'),
    )

    def setUp(self):
        super().setUp()
        self.repo = tempfile.mkdtemp(prefix='fastpath-site-')
        r = lambda *a: subprocess.run(list(a), cwd=self.repo, capture_output=True, check=False)
        r('git', 'init', '-q')
        r('git', 'config', 'user.email', 't@t')
        r('git', 'config', 'user.name', 't')
        with open(os.path.join(self.repo, 'a.txt'), 'w') as f:
            f.write('one\n')
        r('git', 'add', '-A')
        r('git', 'commit', '-qm', 'base')

    def tearDown(self):
        shutil.rmtree(self.repo, ignore_errors=True)
        super().tearDown()

    def _fast_path(self, model, extra_env):
        return main._run_fast_path(
            {'id': 'T-FP'}, self.repo, [('a.txt', 'one\n')], model, extra_env, creds=CREDS
        )

    def test_codex_one_shot_is_parsed_not_discarded(self):
        res = self._fast_path('gpt-5.6-sol', {})
        self.assertEqual(len(self.codex.calls), 1)
        self.assertEqual(len(self.claude.calls), 0)
        self.assertIsNotNone(res, 'valid codex ops must be applied, not fall back')
        self.assertEqual(res.status, 'IMPLEMENTED')
        self.assertEqual(res.files, ['a.txt'])
        with open(os.path.join(self.repo, 'a.txt')) as f:
            self.assertEqual(f.read(), 'two\n')
        # Dialect-aware metrics: no codex usage event ⇒ cost UNREPORTED (None),
        # never the Claude parser's fabricated 0.0.
        self.assertIsNone(res.metrics.get('cost_usd'))
        self.assertEqual(res.metrics.get('route'), 'fast-path')

    def test_claude_one_shot_behaviour_is_unchanged(self):
        res = self._fast_path('claude-sonnet-4-6', {'ANTHROPIC_API_KEY': 'sk-ant-x'})
        self.assertEqual(len(self.claude.calls), 1)
        self.assertEqual(len(self.codex.calls), 0)
        self.assertEqual(res.status, 'IMPLEMENTED')
        with open(os.path.join(self.repo, 'a.txt')) as f:
            self.assertEqual(f.read(), 'two\n')


_RULEBOOK_MD = '## API\n\nOne rule body.'


class ScanCellDispatchTest(_SiteDispatchCase):
    """Site 5: the whole-repo rulebook scan (_run_scan_cell) — the auditor model
    dispatches per dialect AND its result is decoded per dialect, so a codex
    auditor's markdown never lands JSON-escaped and its cost is never the Claude
    parser's 0.0."""

    claude_text = json.dumps(
        {
            'type': 'assistant',
            'message': {
                'content': [{'type': 'text', 'text': f'<<<RULEBOOK>>>\n{_RULEBOOK_MD}\n<<<END>>>'}]
            },
        }
    )
    codex_text = json.dumps(
        {
            'type': 'item.completed',
            'item': {'type': 'agent_message', 'text': f'<<<RULEBOOK>>>\n{_RULEBOOK_MD}\n<<<END>>>'},
        }
    )

    def setUp(self):
        super().setUp()
        self.posts = []
        self._orig_post = main._post_scan_result
        main._post_scan_result = lambda *a, **kw: self.posts.append(kw)
        self._orig_fetch = main._fetch_credentials
        main._fetch_credentials = lambda *a, **kw: {
            'anthropic_key': 'sk-ant-x',
            'provider_keys': {'openai': 'sk-openai-x'},
        }
        self._orig_root = main.REPO_ROOT
        self.repo = tempfile.mkdtemp(prefix='scan-site-')
        main.REPO_ROOT = self.repo
        self._orig_auditor = main._AUDITOR_PERSONA
        main._AUDITOR_PERSONA = main._AUDITOR_PERSONA or 'You are the auditor.'

    def tearDown(self):
        main._post_scan_result = self._orig_post
        main._fetch_credentials = self._orig_fetch
        main.REPO_ROOT = self._orig_root
        main._AUDITOR_PERSONA = self._orig_auditor
        shutil.rmtree(self.repo, ignore_errors=True)
        super().tearDown()

    def _scan(self, agent_models=None):
        data = {'scan_id': 'S-1', 'default_branch': 'main'}
        if agent_models is not None:
            data['agent_models'] = agent_models
        main._run_scan_cell(data, 'tok', 'http://localhost:9', {})
        self.assertTrue(self.posts, 'the scan must always post a terminal result')
        return self.posts[-1]

    def test_gpt_auditor_reaches_codex_and_markdown_is_decoded(self):
        # The CLI route: an API-key GPT auditor runs on the owned HTTP loop
        # (`review_vendor.lit_provider_for`); a ChatGPT sign-in still runs here, on codex.
        from unittest import mock

        rvv = main._seam_module('review_vendor')
        with mock.patch.object(rvv, 'lit_provider_for', return_value=None):
            posted = self._scan({'auditor': 'gpt-5.6-sol'})
        self.assertEqual(len(self.codex.calls), 1, posted.get('error'))
        self.assertEqual(len(self.claude.calls), 0)
        self.assertNotIn('ANTHROPIC_API_KEY', self.codex.calls[0]['env'])
        self.assertTrue(posted.get('ok'), posted.get('error'))
        # REAL newlines — not the JSON-escaped form recovered off the raw stream.
        self.assertEqual(posted['system_md'], _RULEBOOK_MD)
        self.assertNotIn('\\n', posted['system_md'])

    def test_a_scan_with_no_auditor_is_refused_and_runs_nothing(self):
        posted = self._scan()
        self.assertEqual((len(self.claude.calls), len(self.codex.calls)), (0, 0))
        self.assertFalse(posted.get('ok'))
        self.assertIn('no model is selected', posted.get('error'))

    def test_a_claude_auditor_reaches_claude_with_unchanged_arguments(self):
        posted = self._scan({'auditor': 'claude-sonnet-4-6'})
        self.assertEqual(len(self.claude.calls), 1, posted.get('error'))
        self.assertEqual(len(self.codex.calls), 0)
        call = self.claude.calls[0]
        self.assertEqual(call['model'], 'claude-sonnet-4-6')
        self.assertEqual(call['tools'], 'Read,Grep,Glob')
        self.assertEqual(call['timeout'], 900)
        self.assertEqual(call['env'].get('ANTHROPIC_API_KEY'), 'sk-ant-x')
        self.assertTrue(posted.get('ok'), posted.get('error'))
        self.assertEqual(posted['system_md'], _RULEBOOK_MD)


if __name__ == '__main__':
    unittest.main()
