"""The dark owned-loop path for the read-only review stages (premap + rulebook scan).

The 2026-09-04 parity audit marks 'Coding · premap + rulebook scan' DEGRADED on
codex: the `tools='Read,Grep,Glob'` allowlist maps onto `--sandbox read-only` with
the tool names dropped (runtime_codex.build_cmd), and every codex call pins
`project_doc_max_bytes=0` + `--ignore-rules`, so the stage runs blind to the repo's
own instruction docs with only a generic shell to explore with. The close is the
owned loop: vendor_tools.tool_round with jailed read tools rooted at the worktree —
DARK by default (today's CLI path byte-identical), lit per R272 by
VARIC_HTTP_PROVIDERS + 'premap' in VARIC_HTTP_SURFACES.
"""

import os
import subprocess
import tempfile
import unittest
from unittest import mock

try:
    import main as rm
    import review as rv
    import review_vendor as rvv
except ImportError:
    from runner import main as rm
    from runner import review as rv
    from runner import review_vendor as rvv

from llm_core import vendor_complete as vc
from llm_core import vendor_tools as vt

OPENAI_MODEL = 'gpt-5.6-terra'
GOOGLE_MODEL = 'gemini-3.6-flash'

DARK_ENV = {'VARIC_HTTP_PROVIDERS': '', 'VARIC_HTTP_SURFACES': ''}
LIT_ENV = {'VARIC_HTTP_PROVIDERS': 'openai,google', 'VARIC_HTTP_SURFACES': 'premap'}

TICKET = {'id': 'T-1', 'raw_markdown': 'Change the login copy.'}

FINAL_MAP = (
    'CODEBASE MAP\n\nLogin copy lives in LoginForm.tsx.\n\n'
    '```json\n{"relevant_files": ["src/LoginForm.tsx"], "where_to_change": "line 7", '
    '"conventions": [], "risks": [], "notes": ""}\n```'
)


def _round(text='', tool_calls=None, stop_reason=None):
    calls = tool_calls or []
    return vt.RoundResult(
        text,
        calls,
        stop_reason or ('tool_use' if calls else 'end_turn'),
        OPENAI_MODEL,
        input_tokens=100,
        output_tokens=50,
    )


class LitGateTest(unittest.TestCase):
    def test_dark_by_default(self):
        with mock.patch.dict(os.environ, DARK_ENV):
            self.assertIsNone(rvv.lit_provider_for(OPENAI_MODEL))

    def test_provider_without_surface_stays_dark(self):
        with mock.patch.dict(
            os.environ, {'VARIC_HTTP_PROVIDERS': 'openai', 'VARIC_HTTP_SURFACES': ''}
        ):
            self.assertIsNone(rvv.lit_provider_for(OPENAI_MODEL))

    def test_surface_without_provider_stays_dark(self):
        with mock.patch.dict(
            os.environ, {'VARIC_HTTP_PROVIDERS': '', 'VARIC_HTTP_SURFACES': 'premap'}
        ):
            self.assertIsNone(rvv.lit_provider_for(OPENAI_MODEL))

    def test_lit_names_the_provider(self):
        with mock.patch.dict(os.environ, LIT_ENV):
            self.assertEqual(rvv.lit_provider_for(OPENAI_MODEL), 'openai')
            self.assertEqual(rvv.lit_provider_for(GOOGLE_MODEL), 'google')

    def test_a_chatgpt_sign_in_runs_on_the_codex_cli_even_lit(self):
        # A sign-in has no API key to drive the owned HTTP loop with; only codex spends it.
        with mock.patch.dict(os.environ, LIT_ENV):
            self.assertIsNone(rvv.lit_provider_for(OPENAI_MODEL, {'codex_auth': '{"tokens": {}}'}))
            self.assertEqual(rvv.lit_provider_for(GOOGLE_MODEL, {'codex_auth': '{}'}), 'google')

    def test_uncataloged_model_stays_dark_even_lit(self):
        with mock.patch.dict(os.environ, LIT_ENV):
            self.assertIsNone(rvv.lit_provider_for('not-a-model'))


class StageKeyTest(unittest.TestCase):
    """The credential is the runner's per-vendor key exactly as run_model resolves
    it — never ambient env."""

    def test_openai_key_from_provider_map(self):
        creds = {'provider_keys': {'openai': ' sk-o '}}
        self.assertEqual(rvv._stage_key('openai', creds), 'sk-o')

    def test_google_key_from_provider_map(self):
        creds = {'provider_keys': {'google': 'g-key', 'openai': 'sk-o'}}
        self.assertEqual(rvv._stage_key('google', creds), 'g-key')

    def test_anthropic_api_key_mode(self):
        self.assertEqual(rvv._stage_key('anthropic', {'anthropic_key': 'a-key'}), 'a-key')

    def test_anthropic_subscription_has_no_http_key(self):
        creds = {'auth_mode': 'subscription', 'oauth_token': 't', 'anthropic_key': 'stray'}
        self.assertEqual(rvv._stage_key('anthropic', creds), '')

    def test_missing_creds_never_fall_back_to_ambient(self):
        with mock.patch.dict(os.environ, {'OPENAI_API_KEY': 'ambient'}):
            self.assertEqual(rvv._stage_key('openai', None), '')


class JailTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='rvv-jail-')
        self.addCleanup(lambda: subprocess.run(['rm', '-rf', self.root], check=False))
        with open(os.path.join(self.root, 'a.py'), 'w') as f:
            f.write('needle = 1\n')
        os.makedirs(os.path.join(self.root, 'pkg'))
        with open(os.path.join(self.root, 'pkg', 'b.py'), 'w') as f:
            f.write('haystack\n')

    def test_read_inside_worktree(self):
        self.assertIn('needle = 1', rvv._tool_read_file(self.root, 'a.py'))

    def test_dotdot_escape_refused(self):
        out = rvv._tool_read_file(self.root, '../' + os.path.basename(self.root) + '/../a')
        self.assertIn('[refused]', out)

    def test_absolute_path_refused(self):
        self.assertIn('[refused]', rvv._tool_read_file(self.root, '/etc/passwd'))

    def test_sibling_prefix_escape_refused(self):
        # /x/tree must not grant /x/tree-evil — a bare startswith(root) would.
        evil = self.root + 'evil'
        os.makedirs(evil)
        self.addCleanup(lambda: subprocess.run(['rm', '-rf', evil], check=False))
        with open(os.path.join(evil, 'f.txt'), 'w') as f:
            f.write('sibling secret')
        out = rvv._tool_read_file(self.root, '../' + os.path.basename(evil) + '/f.txt')
        self.assertIn('[refused]', out)
        self.assertNotIn('sibling secret', out)

    def test_symlink_escape_refused(self):
        outside = tempfile.NamedTemporaryFile(delete=False, suffix='.txt')
        outside.write(b'secret')
        outside.close()
        self.addCleanup(os.unlink, outside.name)
        os.symlink(outside.name, os.path.join(self.root, 'link.txt'))
        out = rvv._tool_read_file(self.root, 'link.txt')
        self.assertIn('[refused]', out)
        self.assertNotIn('secret', out)

    def test_read_size_cap(self):
        with open(os.path.join(self.root, 'big.txt'), 'w') as f:
            f.write('x' * (60 * 1024))
        out = rvv._tool_read_file(self.root, 'big.txt')
        self.assertLess(len(out), 51 * 1024 + 200)
        self.assertIn('truncated', out)

    def test_grep_finds_and_names_the_file(self):
        out = rvv._tool_grep(self.root, 'needle')
        self.assertIn('a.py', out)
        self.assertIn('needle = 1', out)

    def test_grep_path_escape_refused(self):
        self.assertIn('[refused]', rvv._tool_grep(self.root, 'x', path='../../etc'))

    def test_grep_result_cap(self):
        with open(os.path.join(self.root, 'many.txt'), 'w') as f:
            f.write('hit\n' * 200)
        out = rvv._tool_grep(self.root, 'hit')
        self.assertLessEqual(out.count('many.txt'), 50)
        self.assertIn('clipped', out)

    def test_list_files(self):
        out = rvv._tool_list_files(self.root, '**/*.py')
        self.assertIn('a.py', out)
        self.assertIn(os.path.join('pkg', 'b.py'), out)

    def test_list_files_dotdot_refused(self):
        self.assertIn('[refused]', rvv._tool_list_files(self.root, '../*'))


class LoopTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='rvv-loop-')
        self.addCleanup(lambda: subprocess.run(['rm', '-rf', self.root], check=False))
        with open(os.path.join(self.root, 'x.py'), 'w') as f:
            f.write('the real content\n')

    def test_loop_executes_tools_and_returns_final_text(self):
        seen = []

        def fake_round(provider, model, api_key, messages, tools, **kw):
            seen.append([dict(m) for m in messages])
            if len(seen) == 1:
                return _round(
                    'exploring', [{'id': 'c1', 'name': 'read_file', 'input': {'path': 'x.py'}}]
                )
            return _round(FINAL_MAP)

        with mock.patch.object(vt, 'tool_round', side_effect=fake_round):
            text, cost = rvv.run_readonly_stage(
                'map it', OPENAI_MODEL, 'openai', self.root, {'provider_keys': {'openai': 'k'}}, 60
            )
        self.assertIn('LoginForm.tsx', text)
        # The tool actually ran against the worktree: round 2's transcript carries
        # the real file content as a tool_result.
        second = seen[1]
        result_msg = second[-1]
        self.assertIn('the real content', str(result_msg))

    def test_the_rounds_cache_counts_reach_the_price_seam(self):
        priced = []

        def fake_round(provider, model, api_key, messages, tools, **kw):
            if len(messages) == 1:
                return _round(
                    'exploring', [{'id': 'c1', 'name': 'read_file', 'input': {'path': 'x.py'}}]
                )
            r = _round(FINAL_MAP)
            r.input_tokens, r.cache_read, r.cache_write = 50, 3000, 700
            return r

        with (
            mock.patch.object(vt, 'tool_round', side_effect=fake_round),
            mock.patch.object(
                rm._rt_codex, 'derive_cost_usd', side_effect=lambda m, u: priced.append(dict(u))
            ),
        ):
            rvv.run_readonly_stage(
                'map it', OPENAI_MODEL, 'openai', self.root, {'provider_keys': {'openai': 'k'}}, 60
            )
        (usage,) = priced
        # the seam's `input_tokens` is the TOTAL (cache read is a subset of it, codex-style)
        self.assertEqual((usage['cache_read'], usage['cache_write']), (3000, 700))
        self.assertGreaterEqual(usage['input_tokens'], 3000 + 700 + 50)

    def test_a_server_model_dials_the_projects_server_on_its_own_key(self):
        seen = []

        def fake_round(provider, model, api_key, messages, tools, **kw):
            seen.append((provider, api_key, kw.get('base_url'), kw.get('max_tokens')))
            return _round(FINAL_MAP)

        server = {'base_url': 'https://varic.test/llm/endpoint', 'token': 'vjt_job', 'wire': 'messages',
                  'windows': {'qwen3:8b': 16384}, 'execution_mode': 'cloud'}  # fmt: skip
        public = [(2, 1, 6, '', ('93.184.216.34', 443))]
        with (
            mock.patch.object(vt, 'tool_round', side_effect=fake_round),
            mock.patch('socket.getaddrinfo', return_value=public),
        ):
            rvv.run_readonly_stage(
                'map it', 'endpoint/qwen3:8b', 'endpoint', self.root, {'endpoint': server}, 60
            )
        ((provider, key, base, max_tokens),) = seen
        self.assertEqual((provider, key, base), ('endpoint', 'vjt_job', server['base_url']))
        self.assertLess(max_tokens, 16384)

    def test_a_cloud_project_may_not_dial_its_servers_lan_address(self):
        lan = {'base_url': 'http://192.168.1.20:11434', 'token': 'zz', 'wire': 'messages'}
        for plane, refused in (('cloud', True), ('', True), ('local', False)):
            seen = []

            def fake_round(*args, seen=seen, **kw):
                seen.append(kw.get('base_url'))
                return _round(FINAL_MAP)

            creds = {'endpoint': {**lan, 'execution_mode': plane}}
            with (
                self.subTest(plane=plane),
                mock.patch.object(vt, 'tool_round', side_effect=fake_round),
            ):
                if refused:
                    with self.assertRaises(vt.VendorRefused):
                        rvv.run_readonly_stage(
                            'map', 'endpoint/q', 'endpoint', self.root, creds, 60
                        )
                    self.assertEqual(seen, [])
                else:
                    rvv.run_readonly_stage('map', 'endpoint/q', 'endpoint', self.root, creds, 60)
                    self.assertEqual(seen, [lan['base_url']])

    def test_escape_attempt_gets_refusal_not_content(self):
        def fake_round(provider, model, api_key, messages, tools, **kw):
            if len(messages) == 1:
                return _round(
                    '', [{'id': 'c1', 'name': 'read_file', 'input': {'path': '/etc/passwd'}}]
                )
            payload = str(messages[-1])
            assert '[refused]' in payload, payload
            assert 'root:' not in payload
            return _round(FINAL_MAP)

        with mock.patch.object(vt, 'tool_round', side_effect=fake_round):
            text, _ = rvv.run_readonly_stage(
                'map it', OPENAI_MODEL, 'openai', self.root, {'provider_keys': {'openai': 'k'}}, 60
            )
        self.assertIn('LoginForm.tsx', text)

    def test_unknown_tool_is_an_error_result_not_a_crash(self):
        def fake_round(provider, model, api_key, messages, tools, **kw):
            if len(messages) == 1:
                return _round('', [{'id': 'c1', 'name': 'edit_file', 'input': {'path': 'x.py'}}])
            assert '[error]' in str(messages[-1])
            return _round(FINAL_MAP)

        with mock.patch.object(vt, 'tool_round', side_effect=fake_round):
            text, _ = rvv.run_readonly_stage(
                'map it', OPENAI_MODEL, 'openai', self.root, {'provider_keys': {'openai': 'k'}}, 60
            )
        self.assertIn('LoginForm.tsx', text)

    def test_exhausted_deadline_raises_timeout(self):
        with mock.patch.object(vt, 'tool_round', side_effect=AssertionError('must not call')):
            with self.assertRaises(subprocess.TimeoutExpired):
                rvv.run_readonly_stage(
                    'map it',
                    OPENAI_MODEL,
                    'openai',
                    self.root,
                    {'provider_keys': {'openai': 'k'}},
                    0,
                )

    def test_cost_derived_from_usage(self):
        with mock.patch.object(vt, 'tool_round', return_value=_round(FINAL_MAP)):
            _, cost = rvv.run_readonly_stage(
                'map it', OPENAI_MODEL, 'openai', self.root, {'provider_keys': {'openai': 'k'}}, 60
            )
        self.assertIsInstance(cost, float)
        self.assertGreater(cost, 0)


class PremapDispatchTest(unittest.TestCase):
    """_sherlock_premap: dark → today's CLI path byte-identical; lit → the owned
    loop, and VendorRefused lands on the stage's normal failure surface (skip)."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='rvv-premap-')
        self.addCleanup(lambda: subprocess.run(['rm', '-rf', self.root], check=False))
        self._persona = mock.patch.object(rm, '_SHERLOCK_PERSONA', 'SHERLOCK BODY')
        self._persona.start()
        self.addCleanup(self._persona.stop)

    def _premap(self, model, creds=None):
        return rv._sherlock_premap(
            TICKET, self.root, model, 'http://x', 'tok', None, creds=creds or {}
        )

    def test_dark_uses_run_model_and_never_the_loop(self):
        res = mock.MagicMock(text='', lines=[])
        with (
            mock.patch.dict(os.environ, DARK_ENV),
            mock.patch.object(rm, 'run_model', return_value=res) as m_run,
            mock.patch.object(rvv, 'run_readonly_stage', side_effect=AssertionError('lit!')),
        ):
            self._premap(OPENAI_MODEL)
        m_run.assert_called_once()
        self.assertEqual(m_run.call_args.kwargs['tools'], 'Read,Grep,Glob')

    def test_lit_uses_the_loop_and_never_the_cli(self):
        with (
            mock.patch.dict(os.environ, LIT_ENV),
            mock.patch.object(rm, 'run_model', side_effect=AssertionError('CLI spawned')),
            mock.patch.object(rvv, 'run_readonly_stage', return_value=(FINAL_MAP, 0.01)) as m_loop,
        ):
            out = self._premap(OPENAI_MODEL, creds={'provider_keys': {'openai': 'k'}})
        m_loop.assert_called_once()
        # Same output contract the stage parses today: structured handoff + prose map.
        self.assertIn('PRE-MAP (structured handoff from Sherlock', out)
        self.assertIn('src/LoginForm.tsx', out)
        self.assertIn('CODEBASE MAP', out)

    def test_vendor_refused_skips_like_any_stage_failure(self):
        with (
            mock.patch.dict(os.environ, LIT_ENV),
            mock.patch.object(rm, 'run_model', side_effect=AssertionError('CLI spawned')),
            mock.patch.object(
                rvv,
                'run_readonly_stage',
                side_effect=vc.VendorRefused('openai', 'no key connected'),
            ),
        ):
            out = self._premap(OPENAI_MODEL)
        self.assertEqual(out, '')

    def test_claude_model_stays_on_cli_even_when_lit(self):
        # 'premap' lit and anthropic enabled would light claude too — that is the
        # declared contract; but a model with NO enabled provider must stay dark.
        res = mock.MagicMock(text='', lines=[])
        with (
            mock.patch.dict(
                os.environ, {'VARIC_HTTP_PROVIDERS': 'openai', 'VARIC_HTTP_SURFACES': 'premap'}
            ),
            mock.patch.object(rm, 'run_model', return_value=res) as m_run,
        ):
            self._premap('claude-sonnet-4-6')
        m_run.assert_called_once()


class ScanDispatchTest(unittest.TestCase):
    """_run_scan_cell: same dark gate, same loop, the scan's own failure surface
    (a not-ok post) for a refusal."""

    RULEBOOK = '<<<RULEBOOK>>>\n## api\n\n### style\n\nREST (api.py)\n<<<END>>>'

    def setUp(self):
        try:
            import scan as sc
        except ImportError:
            from runner import scan as sc
        self.sc = sc
        for target, value in (
            (mock.patch.object(rm, '_AUDITOR_PERSONA', 'AUDITOR BODY'), None),
            (
                mock.patch.object(
                    rm, '_fetch_credentials', return_value={'provider_keys': {'openai': 'k'}}
                ),
                None,
            ),
        ):
            target.start()
            self.addCleanup(target.stop)
        self.scan_data = {
            'scan_id': 'sid-9',
            'default_branch': 'main',
            'agent_models': {'auditor': OPENAI_MODEL},
        }

    def _posted(self, m_post):
        calls = [c for c in m_post.call_args_list if 'scan-result' in c.args[0]]
        self.assertEqual(len(calls), 1)
        return calls[0].kwargs['json']

    @mock.patch('runner.main.requests.post', return_value=mock.Mock(status_code=200))
    @mock.patch('runner.main.subprocess.run')
    def test_lit_scan_routes_through_the_loop(self, m_git, m_post):
        m_git.return_value = mock.MagicMock(stdout='deadbeef\n', returncode=0)
        with (
            mock.patch.dict(os.environ, LIT_ENV),
            mock.patch.object(rm, 'run_model', side_effect=AssertionError('CLI spawned')),
            mock.patch.object(
                rvv, 'run_readonly_stage', return_value=(self.RULEBOOK, 0.02)
            ) as m_loop,
        ):
            self.sc._run_scan_cell(self.scan_data, 'tok', 'http://x', {})
        payload = self._posted(m_post)
        self.assertTrue(payload['ok'])
        self.assertIn('## api', payload['system_md'])
        self.assertAlmostEqual(payload['cost_usd'], 0.02)
        args = m_loop.call_args.args
        self.assertEqual(args[1], OPENAI_MODEL)
        self.assertEqual(args[2], 'openai')
        self.assertEqual(args[3], rm.REPO_ROOT)
        self.assertEqual(args[5], 900)

    @mock.patch('runner.main.requests.post', return_value=mock.Mock(status_code=200))
    @mock.patch('runner.main.subprocess.run')
    def test_lit_scan_vendor_refused_posts_not_ok(self, m_git, m_post):
        m_git.return_value = mock.MagicMock(stdout='deadbeef\n', returncode=0)
        with (
            mock.patch.dict(os.environ, LIT_ENV),
            mock.patch.object(rm, 'run_model', side_effect=AssertionError('CLI spawned')),
            mock.patch.object(
                rvv,
                'run_readonly_stage',
                side_effect=vc.VendorRefused('openai', 'no key connected'),
            ),
        ):
            self.sc._run_scan_cell(self.scan_data, 'tok', 'http://x', {})
        payload = self._posted(m_post)
        self.assertFalse(payload['ok'])
        self.assertIn('no key connected', payload['error'])

    @mock.patch('runner.main.requests.post', return_value=mock.Mock(status_code=200))
    @mock.patch('runner.main.subprocess.run')
    def test_dark_scan_never_touches_the_loop(self, m_git, m_post):
        m_git.return_value = mock.MagicMock(stdout='deadbeef\n', returncode=0)
        res = mock.MagicMock(text=self.RULEBOOK, lines=[])
        with (
            mock.patch.dict(os.environ, DARK_ENV),
            mock.patch.object(rm, 'run_model', return_value=res) as m_run,
            mock.patch.object(rvv, 'run_readonly_stage', side_effect=AssertionError('lit!')),
        ):
            self.sc._run_scan_cell(self.scan_data, 'tok', 'http://x', {})
        m_run.assert_called_once()
        self.assertEqual(m_run.call_args.kwargs['tools'], 'Read,Grep,Glob')


if __name__ == '__main__':
    unittest.main()
