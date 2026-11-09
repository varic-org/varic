import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

try:
    import main as rm  # when run from runner/
except ImportError:
    from runner import main as rm


def _result_line(is_error=False, api_error_status=None, result=''):
    ev = {'type': 'result', 'is_error': is_error, 'result': result}
    if api_error_status is not None:
        ev['api_error_status'] = api_error_status
    return json.dumps(ev, separators=(',', ':')) + '\n'


class TestParseWorkerResult(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cwd = self.tmp.name  # NOT a git repo — no changes ever detected

    def test_auth_error_is_infra(self):
        ticket = {'id': 'T-1', 'raw_markdown': 'edit src/app/Missing.tsx'}
        lines = [
            _result_line(
                is_error=True,
                api_error_status=401,
                result='Invalid API key · authentication_failed',
            )
        ]
        result = rm._parse_worker_result(lines, self.cwd, ticket)
        self.assertEqual(result.status, 'BLOCKED')
        self.assertEqual(result.error_kind, 'infra')
        self.assertIn('Anthropic rejected the API key', result.error_message)
        self.assertIn('401', result.error_message)
        # The agent never ran — Guard 3's path hint must NOT pollute the note.
        self.assertNotIn('ticket path issue', result.notes)
        self.assertEqual(result.notes, result.error_message)

    def test_generic_cli_error_is_infra(self):
        lines = [_result_line(is_error=True, api_error_status=529, result='Overloaded')]
        result = rm._parse_worker_result(lines, self.cwd, {})
        self.assertEqual(result.status, 'BLOCKED')
        self.assertEqual(result.error_kind, 'infra')
        self.assertIn('Overloaded', result.error_message)

    def test_auth_text_without_status_is_infra(self):
        # Older CLIs omit api_error_status — auth-looking result text classifies the same.
        lines = [_result_line(is_error=True, result='invalid x-api-key')]
        result = rm._parse_worker_result(lines, self.cwd, {})
        self.assertEqual(result.error_kind, 'infra')
        self.assertIn('Anthropic rejected the API key', result.error_message)

    def test_result_substring_in_other_event_is_ignored(self):
        # An assistant/tool event whose TEXT contains '"type":"result"' must not be
        # mistaken for the terminal result event (it would short-circuit classification).
        decoy = (
            json.dumps(
                {'type': 'assistant', 'text': 'the event {"type":"result"} means the run ended'}
            )
            + '\n'
        )
        lines = [
            decoy,
            _result_line(is_error=True, api_error_status=401, result='authentication_failed'),
        ]
        result = rm._parse_worker_result(lines, self.cwd, {})
        self.assertEqual(result.error_kind, 'infra')
        self.assertIn('Anthropic rejected the API key', result.error_message)

    def test_multiple_result_events_last_wins(self):
        # In-session retries can emit several result events — the LAST is authoritative.
        lines = [
            _result_line(is_error=True, api_error_status=529, result='Overloaded'),
            _result_line(is_error=False, result='done'),
        ]
        result = rm._parse_worker_result(lines, self.cwd, {})
        self.assertEqual(result.error_kind, 'agent')  # clean final result → not infra

    def test_unparseable_result_line_is_skipped(self):
        lines = [
            'garbage "type":"result" not json\n',
            _result_line(is_error=True, result='invalid api key'),
        ]
        result = rm._parse_worker_result(lines, self.cwd, {})
        self.assertEqual(result.error_kind, 'infra')

    def test_plain_no_changes_is_agent(self):
        ticket = {'id': 'T-2', 'raw_markdown': 'edit src/app/Missing.tsx'}
        lines = [_result_line(is_error=False, result='done')]
        result = rm._parse_worker_result(lines, self.cwd, ticket)
        self.assertEqual(result.status, 'BLOCKED')
        self.assertEqual(result.error_kind, 'agent')
        self.assertIn('no changes produced', result.notes)
        self.assertIn('ticket path issue', result.notes)  # Guard 3 hint intact
        self.assertEqual(result.error_message, result.notes)

    def test_implemented_commit_has_no_error(self):
        repo = tempfile.TemporaryDirectory()
        self.addCleanup(repo.cleanup)

        def git(*args):
            return subprocess.run(
                ['git', '-c', 'user.email=t@t', '-c', 'user.name=t', *args],
                cwd=repo.name,
                check=True,
                capture_output=True,
                text=True,
            )

        git('init')
        git('commit', '--allow-empty', '-m', 'base')
        base_head = git('rev-parse', 'HEAD').stdout.strip()
        with open(os.path.join(repo.name, 'a.txt'), 'w') as f:
            f.write('content')
        git('add', '-A')
        git('commit', '-m', 'change')

        result = rm._parse_worker_result(
            [_result_line()], repo.name, {'id': 'T-3', 'raw_markdown': ''}, base_head
        )
        self.assertEqual(result.status, 'IMPLEMENTED')
        self.assertEqual(result.files, ['a.txt'])
        self.assertEqual(result.error_kind, '')
        self.assertEqual(result.error_message, '')


class TestRedactSecrets(unittest.TestCase):
    def test_scrubs_url_userinfo(self):
        self.assertEqual(
            rm._redact_secrets('push https://x-access-token:ghp_abc@github.com/o/r failed'),
            'push https://***@github.com/o/r failed',
        )

    def test_scrubs_bare_tokens(self):
        out = rm._redact_secrets('token ghp_' + 'a' * 36 + ' rejected; key sk-ant-' + 'b' * 24)
        self.assertNotIn('ghp_' + 'a' * 36, out)
        self.assertNotIn('sk-ant-' + 'b' * 24, out)
        self.assertIn('***', out)

    def test_leaves_clean_text_alone(self):
        msg = 'git push of runner/job-9 failed: remote rejected (protected branch)'
        self.assertEqual(rm._redact_secrets(msg), msg)

    def test_scrubs_every_model_key_shape(self):
        shapes = [
            'vjt_' + 'a' * 30,
            'sk-' + 'b' * 30,
            'sk-proj-' + 'c' * 30,
            'AIza' + 'd' * 35,
            'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.sig_part-x',
        ]
        out = rm._redact_secrets('server said: ' + ' / '.join(shapes))
        for secret in shapes:
            self.assertNotIn(secret, out)

    def test_scrubs_the_claims_own_values_whatever_their_shape(self):
        token, key, refresh = 'own-server-key-123', 'plainkey-456789', 'refresh-tok-abcdef'
        rm._creds.remember(
            {
                'endpoint': {'token': token},
                'provider_keys': {'moonshot': key},
                'codex_auth': json.dumps({'tokens': {'refresh_token': refresh}}),
            }
        )
        try:
            out = rm._redact_secrets(f'401 for {token}; also {key} and {refresh}')
        finally:
            rm._creds.KNOWN.clear()
        self.assertEqual(out, '401 for ***; also *** and ***')


class TestRetryBlockedTicketFailFast(unittest.TestCase):
    def test_infra_block_skips_all_retries(self):
        wr = rm.WorkerResult(
            ticket={'id': 'T-9'},
            status='BLOCKED',
            files=[],
            notes='key bad',
            error_kind='infra',
            error_message='Anthropic rejected the API key (401)',
        )
        with (
            mock.patch.object(rm, '_run_worker') as run_worker,
            mock.patch.object(rm, '_git') as git,
        ):
            out = rm._retry_blocked_ticket(
                wr,
                {'id': 'T-9'},
                '',
                '/tmp',
                'http://x',
                'tok',
                None,
                'claude-haiku-4-5',
                'claude-sonnet-4-6',
            )
            run_worker.assert_not_called()
            git.assert_not_called()
        self.assertIs(out, wr)

    def test_agent_block_still_retries(self):
        wr = rm.WorkerResult(
            ticket={'id': 'T-8'},
            status='BLOCKED',
            files=[],
            notes='no changes produced',
            error_kind='agent',
            error_message='no changes produced',
        )
        recovered = rm.WorkerResult(
            ticket={'id': 'T-8'}, status='IMPLEMENTED', files=['a.py'], notes=''
        )
        with (
            mock.patch.object(rm, '_run_worker', return_value=recovered) as run_worker,
            mock.patch.object(rm, '_git'),
        ):
            out = rm._retry_blocked_ticket(
                wr,
                {'id': 'T-8'},
                '',
                '/tmp',
                'http://x',
                'tok',
                None,
                'claude-haiku-4-5',
                'claude-sonnet-4-6',
            )
            run_worker.assert_called_once()
        self.assertEqual(out.status, 'IMPLEMENTED')


class CodexFailureClassificationTest(unittest.TestCase):
    """A codex CLI/auth failure must classify as INFRA, not 'agent'/"no changes
    produced" — the Claude classifier reads a stream-json result event that codex
    streams never carry, so a dead OpenAI key looked like the agent shrugging
    (and the infra fail-fast never fired). Scoped re-review C2, reproduced."""

    def _codex_fail_lines(self, msg):
        return [
            json.dumps({'type': 'thread.started', 'thread_id': 't'}) + '\n',
            json.dumps({'type': 'turn.failed', 'error': {'message': msg}}) + '\n',
        ]

    def test_codex_auth_failure_is_infra_with_the_real_reason(self):
        ticket = {'id': 'T-C', 'raw_markdown': 'x', '_model': 'gpt-5.6-sol'}
        with tempfile.TemporaryDirectory() as cwd:
            r = rm._parse_worker_result(
                self._codex_fail_lines('401 Unauthorized: invalid api key'), cwd, ticket
            )
        self.assertEqual(r.status, 'BLOCKED')
        self.assertEqual(r.error_kind, 'infra')
        self.assertIn('401', r.error_message)
        self.assertNotIn('no changes produced', r.notes)

    def test_a_SUCCESSFUL_codex_run_is_not_a_failure(self):
        """THE regression that ate the first real ticket. codex exec always
        prints "Reading additional input from stdin..." to stdout; treating that
        notice as evidence classified every successful run as 'infra', which made
        _parse_worker_result skip commit-on-behalf and discard real edits."""
        lines = [
            'Reading additional input from stdin...\n',
            '{"type":"thread.started","thread_id":"t"}\n',
            '{"type":"turn.completed","usage":{"input_tokens":10,"output_tokens":2}}\n',
        ]
        self.assertEqual(rm._classify_stream_failure(lines, 'gpt-5.6-sol'), ('', ''))

    def test_commit_on_behalf_survives_that_notice(self):
        """End to end: dirty tree + IMPLEMENTED marker + the stdin notice must
        still COMMIT. This is the assertion whose absence lost real work."""
        repo = tempfile.TemporaryDirectory()
        self.addCleanup(repo.cleanup)

        def git(*a):
            return subprocess.run(
                ['git', '-c', 'user.email=t@t', '-c', 'user.name=t', *a],
                cwd=repo.name,
                check=True,
                capture_output=True,
                text=True,
            )

        git('init')
        git('commit', '--allow-empty', '-m', 'base')
        base = git('rev-parse', 'HEAD').stdout.strip()
        with open(os.path.join(repo.name, 'LoginForm.tsx'), 'w') as f:
            f.write('const x = "Trouble logging in"\n')

        marker = (
            '<<<RESULT>>>\n{"status":"IMPLEMENTED","files":["LoginForm.tsx"],'
            '"notes":"copy only"}\n<<<END>>>'
        )
        lines = [
            'Reading additional input from stdin...\n',
            json.dumps(
                {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': marker}}
            )
            + '\n',
            '{"type":"turn.completed","usage":{"input_tokens":10,"output_tokens":2}}\n',
        ]
        r = rm._parse_worker_result(
            lines, repo.name, {'id': 'GE-001', 'raw_markdown': '', '_model': 'gpt-5.6-luna'}, base
        )
        self.assertEqual(r.status, 'IMPLEMENTED')
        self.assertEqual(r.files, ['LoginForm.tsx'])
        self.assertNotIn('no file changes', r.notes)

    def test_commit_on_behalf_works_with_no_git_identity_configured(self):
        """A machine with NO user.email/user.name must still get the agent's work committed.

        Regression: `_commit_uncommitted_work` ran a bare `git commit`, which refuses
        without an identity. On a fresh desktop clone or a CI runner it therefore returned
        '' — HEAD never moved, `changed` came back empty, and a correct run was reported as
        "no changes produced", which is the exact failure that function exists to prevent.
        It went unnoticed because no gate ran this module until test_gate.py started
        discovering tests; the first CI run is what surfaced it.

        Emptying the config is NOT enough to reproduce it: git happily AUTO-DETECTS an
        identity from the username and hostname, so on a developer laptop the commit
        succeeds and the test proves nothing. `user.useConfigOnly=true` is what turns
        auto-detection off and makes git refuse — the same state a bare CI runner is in.
        It is injected through GIT_CONFIG_COUNT/KEY/VALUE so it reaches the git the code
        under test spawns, not just the ones this test spawns. The premise is asserted
        below rather than assumed.
        """
        repo = tempfile.TemporaryDirectory()
        self.addCleanup(repo.cleanup)
        bare_env = {
            **os.environ,
            'GIT_CONFIG_GLOBAL': os.devnull,
            'GIT_CONFIG_SYSTEM': os.devnull,
            'GIT_CONFIG_COUNT': '1',
            'GIT_CONFIG_KEY_0': 'user.useConfigOnly',
            'GIT_CONFIG_VALUE_0': 'true',
        }

        def git(*a, ident=True):
            pre = ['-c', 'user.email=t@t', '-c', 'user.name=t'] if ident else []
            return subprocess.run(
                ['git', *pre, *a],
                cwd=repo.name,
                check=True,
                capture_output=True,
                text=True,
                env=bare_env,
            )

        git('init')
        git('commit', '--allow-empty', '-m', 'base')
        base = git('rev-parse', 'HEAD').stdout.strip()
        # Prove the premise: without an identity git really does refuse here.
        refused = subprocess.run(
            ['git', '-C', repo.name, 'commit', '--allow-empty', '-m', 'x'],
            capture_output=True,
            text=True,
            env=bare_env,
        )
        self.assertNotEqual(
            refused.returncode,
            0,
            'premise broken: git accepted a commit with no identity, so this test proves nothing',
        )

        with open(os.path.join(repo.name, 'LoginForm.tsx'), 'w') as f:
            f.write('const x = "Trouble logging in"\n')
        marker = (
            '<<<RESULT>>>\n{"status":"IMPLEMENTED","files":["LoginForm.tsx"],'
            '"notes":"copy only"}\n<<<END>>>'
        )
        lines = [
            json.dumps(
                {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': marker}}
            )
            + '\n',
        ]
        with mock.patch.dict(os.environ, bare_env, clear=False):
            r = rm._parse_worker_result(
                lines,
                repo.name,
                {'id': 'GE-002', 'raw_markdown': '', '_model': 'gpt-5.6-luna'},
                base,
            )
        self.assertEqual(r.status, 'IMPLEMENTED')
        self.assertEqual(r.files, ['LoginForm.tsx'])
        self.assertNotIn('no file changes', r.notes)

    def test_repo_content_mentioning_billing_is_NOT_an_auth_failure(self):
        """Classification must read turn.failed + notices only — an item payload
        (a model's cat/grep over the repo) that says 'billing 403' is data."""
        ticket = {'id': 'T-C2', 'raw_markdown': 'x', '_model': 'gpt-5.6-sol'}
        lines = [
            json.dumps(
                {
                    'type': 'item.completed',
                    'item': {
                        'type': 'command_execution',
                        'aggregated_output': 'billing 403 unauthorized',
                    },
                }
            )
            + '\n'
        ]
        with tempfile.TemporaryDirectory() as cwd:
            r = rm._parse_worker_result(lines, cwd, ticket)
        self.assertNotEqual(r.error_kind, 'infra')

    def test_claude_streams_still_use_the_claude_classifier(self):
        ticket = {'id': 'T-C3', 'raw_markdown': 'x', '_model': 'claude-sonnet-4-6'}
        with tempfile.TemporaryDirectory() as cwd:
            r = rm._parse_worker_result(
                [_result_line(is_error=True, api_error_status=401, result='authentication_failed')],
                cwd,
                ticket,
            )
        self.assertEqual(r.error_kind, 'infra')
        self.assertIn('Anthropic rejected the API key', r.error_message)


class PromptSandboxAgreementTest(unittest.TestCase):
    """The prompt must not order what the sandbox forbids. Codex's workspace-write
    sandbox denies .git writes, so 'commit your work' made it report honest BLOCKED
    on FINISHED work — and the marker-gated commit-on-behalf then (correctly)
    refused to promote a BLOCKED run. Caught live: D12 sweep attempt 2, cases 1-2,
    both 'Implemented ..., but the required commit could not be created'."""

    TICKET = {'id': 'T1', 'agent': 'codezilla', 'raw_markdown': 'do the thing'}

    def test_codex_prompt_forbids_commit_and_demands_implemented(self):
        p = rm._worker_prompt(self.TICKET, 'ctx', self_commit=False)
        self.assertNotIn('git add -A && git commit', p)
        self.assertIn('Do NOT run git commit', p)
        self.assertIn('NOT a reason to', p)  # uncommitted tree != BLOCKED
        self.assertIn('IMPLEMENTED', p)  # marker contract still stated

    def test_claude_prompt_is_byte_identical_to_before(self):
        """self_commit defaults True; the claude prompt must not move at all."""
        p = rm._worker_prompt(self.TICKET, 'ctx')
        self.assertIn('git add -A && git commit -m "ticket T1', p)
        self.assertNotIn('Do NOT run git commit', p)

    def test_missing_rulebook_is_declared_normal_in_both(self):
        """The other live-caught refusal: rule 1 pointed at a file the runner only
        lays down for projects that HAVE a rulebook; codex obeyed and blocked."""
        for self_commit in (True, False):
            p = rm._worker_prompt(self.TICKET, 'ctx', self_commit=self_commit)
            self.assertIn('If the file does not', p)
            self.assertIn('NEVER a reason to report BLOCKED', p)


class CommitOnBehalfSubjectTest(unittest.TestCase):
    def test_the_commit_says_what_the_ticket_asked_not_its_frontmatter(self):
        repo = tempfile.TemporaryDirectory()
        self.addCleanup(repo.cleanup)

        def git(*a):
            return subprocess.run(
                ['git', '-c', 'user.email=t@t', '-c', 'user.name=t', *a],
                cwd=repo.name, check=True, capture_output=True, text=True,
            ).stdout  # fmt: skip

        git('init', '-q')
        git('commit', '--allow-empty', '-m', 'base')
        with open(os.path.join(repo.name, 'README.md'), 'w') as f:
            f.write('hi\n')
        ticket = {
            'id': 'G1-001',
            'raw_markdown': '---\nid: G1-001\n---\n## What to do\nAdd a line.',
            'what_to_do': 'Add one line to README.md.',
        }
        self.assertTrue(rm._commit_uncommitted_work(repo.name, ticket))
        self.assertEqual(
            git('log', '-1', '--format=%s').strip(), 'ticket G1-001: Add one line to README.md.'
        )


if __name__ == '__main__':
    unittest.main()
