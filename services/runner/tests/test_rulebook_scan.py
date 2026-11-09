"""M2 runner-side rulebook scan tests (mock subprocess + requests).

Covers _parse_scan_markdown (valid Markdown / garbage / missing markers),
_scan_assistant_text recovery from stream-json, and _run_scan_cell end-to-end:
parses marker-Markdown and POSTs system_md; on subprocess error POSTs ok:false; garbage
marker → ok:false. Mirrors test_premap_architect's mock-subprocess style.
"""

import json
import unittest
from unittest import mock

from runner.main import (
    _SCAN_SECTIONS,
    _build_scan_prompt,
    _parse_scan_markdown,
    _run_scan_cell,
    _scan_assistant_text,
)


class TestBuildScanPrompt(unittest.TestCase):
    def test_prompt_has_markers_and_taxonomy(self):
        p = _build_scan_prompt()
        self.assertIn('<<<RULEBOOK>>>', p)
        self.assertIn('<<<END>>>', p)
        # all allowed sections are advertised in the prompt
        for s in _SCAN_SECTIONS:
            self.assertIn(s, p)
        # explicitly forbids writing the file
        self.assertIn('CODEBASE_RULEBOOK.md', p)


class TestParseScanMarkdown(unittest.TestCase):
    def test_valid_block(self):
        text = (
            'blah blah\n<<<RULEBOOK>>>\n'
            '## tests\n\n### location\n\ntests in __tests__/\n'
            '<<<END>>>\ntrailing'
        )
        md = _parse_scan_markdown(text)
        self.assertIsNotNone(md)
        self.assertIn('## tests', md)
        self.assertIn('### location', md)
        self.assertIn('tests in __tests__/', md)

    def test_no_block_returns_none(self):
        self.assertIsNone(_parse_scan_markdown('no markers here'))

    def test_empty_block_returns_none(self):
        self.assertIsNone(_parse_scan_markdown('<<<RULEBOOK>>>  \n\n  <<<END>>>'))

    def test_an_empty_block_says_nothing_was_found_not_that_it_was_unreadable(self):
        from runner.scan import _scan_failure

        self.assertIn('found nothing to write', _scan_failure('<<<RULEBOOK>>>\n<<<END>>>'))
        self.assertIn('could not parse', _scan_failure('no markers here'))

    def test_a_marker_with_a_missing_bracket_still_parses(self):
        for opening, closing in (('<<<RULEBOOK>>', '<<<END>>>'), ('<<RULEBOOK>>>', '<<END>>'),
                                 ('<<< RULEBOOK >>>', '<<<END>>')):  # fmt: skip
            with self.subTest(opening=opening, closing=closing):
                md = _parse_scan_markdown(f'x\n{opening}\n## tests\n\nok\n{closing}\n')
                self.assertEqual(md, '## tests\n\nok')

    def test_an_echoed_example_before_the_block_is_not_the_block(self):
        text = (
            'The output goes between <<<RULEBOOK>>> and <<<END>>>, so:\n'
            '<<<RULEBOOK>>>\n## tests\n\nthe real one\n<<<END>>>'
        )
        self.assertEqual(_parse_scan_markdown(text), '## tests\n\nthe real one')

    def test_an_empty_echoed_block_after_the_real_one_is_skipped(self):
        text = '<<<RULEBOOK>>>\n## tests\n\nreal\n<<<END>>>\nDone: <<<RULEBOOK>>> <<<END>>>'
        self.assertEqual(_parse_scan_markdown(text), '## tests\n\nreal')

    def test_an_opening_marker_mentioned_in_prose_is_skipped(self):
        text = 'I will emit <<<RULEBOOK>>> now.\n<<<RULEBOOK>>>\n## tests\n\nreal\n<<<END>>>'
        self.assertEqual(_parse_scan_markdown(text), '## tests\n\nreal')


class TestScanAssistantText(unittest.TestCase):
    def test_recovers_assistant_text(self):
        stream = '\n'.join(
            [
                json.dumps({'type': 'system', 'subtype': 'init'}),
                json.dumps(
                    {
                        'type': 'assistant',
                        'message': {
                            'content': [
                                {
                                    'type': 'text',
                                    'text': '<<<RULEBOOK>>>\n## api\n\n### style\n\nREST\n<<<END>>>',
                                },
                            ]
                        },
                    }
                ),
                json.dumps({'type': 'result', 'total_cost_usd': 0.1}),
            ]
        )
        out = _scan_assistant_text(stream)
        self.assertIn('<<<RULEBOOK>>>', out)
        self.assertIn('## api', out)

    def test_empty_when_no_assistant(self):
        self.assertEqual(_scan_assistant_text('{"type":"result"}'), '')


def _fake_popen(stdout_lines):
    # _run_scan_cell consumes stdout via iter(proc.stdout.readline, ''), so readline must
    # yield each line then '' (EOF sentinel).
    lines = list(stdout_lines) + ['']
    proc = mock.MagicMock()
    proc.stdout.readline.side_effect = lines
    proc.wait.return_value = 0
    return proc


class TestRunScanCell(unittest.TestCase):
    def setUp(self):
        # _run_scan_cell requires the auditor persona to be loaded; patch it on so the
        # test runs regardless of the runner's repo layout.
        self._patch_persona = mock.patch('runner.main._AUDITOR_PERSONA', 'AUDITOR BODY')
        self._patch_persona.start()
        # The scan fetches the project's Anthropic key to put in the claude subprocess env.
        self._patch_creds = mock.patch(
            'runner.main._fetch_credentials', return_value={'anthropic_key': 'sk-test'}
        )
        self._patch_creds.start()
        self.scan_data = {
            'scan_id': 'sid-1',
            'default_branch': 'main',
            'github_repo': 'o/r',
            'agent_models': {'auditor': 'claude-sonnet-4-6'},
        }

    def tearDown(self):
        self._patch_creds.stop()
        self._patch_persona.stop()

    def _stream_with_block(self):
        return [
            json.dumps(
                {
                    'type': 'assistant',
                    'message': {
                        'content': [
                            {
                                'type': 'text',
                                'text': '<<<RULEBOOK>>>\n'
                                '## api\n\n'
                                '### style\n\n'
                                'REST (api.py)\n'
                                '<<<END>>>',
                            },
                        ]
                    },
                }
            )
            + '\n',
            # real claude stream-json emits compact (no spaces); _extract_run_metrics'
            # regex expects "total_cost_usd":0.25 with no space.
            '{"type":"result","total_cost_usd":0.25,"num_turns":3}\n',
        ]

    @mock.patch('runner.main.requests.post', return_value=mock.Mock(status_code=200))
    @mock.patch('runner.main.subprocess.Popen')
    @mock.patch('runner.main.subprocess.run')
    def test_success_posts_system_md(self, m_run, m_popen, m_post):
        m_run.return_value = mock.MagicMock(stdout='deadbeef\n', returncode=0)
        m_popen.return_value = _fake_popen(self._stream_with_block())

        _run_scan_cell(self.scan_data, 'tok', 'http://x', {'Authorization': 'Bearer tok'})

        result_calls = [c for c in m_post.call_args_list if 'scan-result' in c.args[0]]
        self.assertEqual(len(result_calls), 1)
        payload = result_calls[0].kwargs['json']
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['scan_id'], 'sid-1')
        self.assertEqual(payload['head_commit'], 'deadbeef')
        self.assertIn('## api', payload['system_md'])
        self.assertIn('### style', payload['system_md'])
        self.assertIn('REST', payload['system_md'])
        self.assertAlmostEqual(payload['cost_usd'], 0.25)

    @mock.patch('runner.main.requests.post', return_value=mock.Mock(status_code=200))
    @mock.patch('runner.main.subprocess.run')
    def test_a_scan_whose_cli_was_ended_reports_why_instead_of_holding_its_lease(
        self, m_run, m_post
    ):
        """The no-progress watchdog ends a silent auditor; the scan says so at once."""
        from runner import main

        m_run.return_value = mock.MagicMock(stdout='deadbeef\n', returncode=0)
        ended = main._stop_mod.RunInterrupted('timeout', 'No progress for 15 minutes.')
        with mock.patch.object(main, 'run_model', side_effect=ended):
            _run_scan_cell(self.scan_data, 'tok', 'http://x', {'Authorization': 'Bearer tok'})
        payload = m_post.call_args.kwargs['json']
        self.assertEqual((payload['ok'], payload['error']), (False, 'No progress for 15 minutes.'))

    @mock.patch('runner.main.requests.post', return_value=mock.Mock(status_code=200))
    @mock.patch('runner.main.subprocess.Popen')
    @mock.patch('runner.main.subprocess.run')
    def test_auditor_subprocess_gets_anthropic_key(self, m_run, m_popen, m_post):
        # Regression: the auditor `claude -p` MUST receive ANTHROPIC_API_KEY in its env,
        # or it dies with apiKeySource:none / "Not logged in" (caught only by E2E, not mocks).
        m_run.return_value = mock.MagicMock(stdout='deadbeef\n', returncode=0)
        m_popen.return_value = _fake_popen(self._stream_with_block())

        _run_scan_cell(self.scan_data, 'tok', 'http://x', {'Authorization': 'Bearer tok'})

        env = m_popen.call_args.kwargs['env']
        self.assertEqual(env.get('ANTHROPIC_API_KEY'), 'sk-test')

    @mock.patch('runner.main.requests.post', return_value=mock.Mock(status_code=200))
    @mock.patch('runner.main.subprocess.Popen')
    @mock.patch('runner.main.subprocess.run')
    def test_garbage_marker_posts_not_ok(self, m_run, m_popen, m_post):
        m_run.return_value = mock.MagicMock(stdout='deadbeef\n', returncode=0)
        m_popen.return_value = _fake_popen(['no markers at all\n'])

        _run_scan_cell(self.scan_data, 'tok', 'http://x', {'Authorization': 'Bearer tok'})

        result_calls = [c for c in m_post.call_args_list if 'scan-result' in c.args[0]]
        self.assertEqual(len(result_calls), 1)
        self.assertFalse(result_calls[0].kwargs['json']['ok'])

    @mock.patch('runner.main.requests.post', return_value=mock.Mock(status_code=200))
    @mock.patch('runner.main.subprocess.Popen')
    @mock.patch('runner.main.subprocess.run')
    def test_subprocess_exception_posts_not_ok(self, m_run, m_popen, m_post):
        m_run.return_value = mock.MagicMock(stdout='deadbeef\n', returncode=0)
        m_popen.side_effect = RuntimeError('claude exploded')

        _run_scan_cell(self.scan_data, 'tok', 'http://x', {'Authorization': 'Bearer tok'})

        result_calls = [c for c in m_post.call_args_list if 'scan-result' in c.args[0]]
        self.assertEqual(len(result_calls), 1)
        self.assertFalse(result_calls[0].kwargs['json']['ok'])


if __name__ == '__main__':
    unittest.main()
