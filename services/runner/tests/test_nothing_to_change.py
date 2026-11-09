"""A ticket the repository already satisfies ends DONE ("Nothing to change"), not BLOCKED.

Seen on a real run: "Update src/main.tsx to render the new App structure" when main.tsx
already did. The worker found nothing to change, the runner read zero diff as failure,
re-rolled, forced the fast path, and blocked a ticket that was finished.

Zero diff ALSO means a broken run (a rejected key, an agent that never ran, an unparsed
marker), so only an EXPLICIT claim with a real reason on a clean tree is accepted. Every
other zero-diff outcome still takes the re-roll -> fast-path -> BLOCKED ladder.

Run: cd services && python3 -m pytest -q runner/tests/test_nothing_to_change.py
"""

import json
import os
import subprocess
import tempfile
import unittest
import unittest.mock

from runner import main
from runner.tests.test_chain import _batch, _Drive

REASON = 'src/main.tsx already renders <App /> inside StrictMode; checked src/main.tsx'
CLAIM = (
    '<<<RESULT>>>\n'
    + json.dumps({'status': 'NOTHING_TO_CHANGE', 'files': [], 'notes': REASON})
    + '\n<<<END>>>'
)


def _claim(notes):
    body = json.dumps({'status': 'NOTHING_TO_CHANGE', 'files': [], 'notes': notes})
    return f'<<<RESULT>>>\n{body}\n<<<END>>>'


def _dialects(text):
    """The same assistant message as each runtime streams it."""
    return {
        'claude': text.split('\n'),
        'codex': [
            json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': text}})
        ],
        'pi': [
            json.dumps(
                {
                    'type': 'message_end',
                    'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': text}]},
                }
            )
        ],
    }


def _repo():
    d = tempfile.mkdtemp(prefix='nochange-')
    for args in (['init', '-q'], ['config', 'user.email', 't@t'], ['config', 'user.name', 't']):
        subprocess.run(['git', '-C', d, *args], check=True)
    with open(os.path.join(d, 'main.tsx'), 'w') as f:
        f.write('render(<App />)\n')
    subprocess.run(['git', '-C', d, 'add', '-A'], check=True)
    subprocess.run(['git', '-C', d, 'commit', '-qm', 'base'], check=True)
    return d


def _head(d):
    return subprocess.run(
        ['git', '-C', d, 'rev-parse', 'HEAD'], capture_output=True, text=True
    ).stdout.strip()


def _dirty(d):
    with open(os.path.join(d, 'main.tsx'), 'w') as f:
        f.write('render(<App />, root)\n')


class TheClaimParsesOnEveryRuntime(unittest.TestCase):
    def test_marker_parse_per_dialect(self):
        for runtime, lines in _dialects(f'Checked it.\n{CLAIM}').items():
            with self.subTest(runtime=runtime):
                self.assertEqual(
                    main._extract_marker_json(lines),
                    {'status': 'NOTHING_TO_CHANGE', 'files': [], 'notes': REASON},
                )

    def test_the_prompt_carries_the_claim_and_when_to_use_it(self):
        prompt = main._worker_prompt({'id': 'T-1', 'raw_markdown': 'x'}, '')
        self.assertIn('"status":"NOTHING_TO_CHANGE"', prompt)
        self.assertIn('ALREADY satisfies', prompt)

    def test_the_prompt_echoed_back_is_not_a_claim(self):
        prompt = main._worker_prompt({'id': 'T-1', 'raw_markdown': 'x'}, '')
        for runtime, lines in _dialects(prompt).items():
            with self.subTest(runtime=runtime):
                self.assertIsNone(main._extract_marker_json(lines))


class ParseWorkerResult(unittest.TestCase):
    def setUp(self):
        self.repo = _repo()
        self.base = _head(self.repo)

    def _parse(self, lines, model=None):
        return main._parse_worker_result(
            lines, self.repo, {'id': 'T-1', 'raw_markdown': 'x', '_model': model}, self.base
        )

    def test_claim_on_a_clean_tree_is_nothing_to_change_on_every_runtime(self):
        models = {
            'claude': 'claude-sonnet-4-6',
            'codex': 'gpt-5.6-sol',
            'pi': 'endpoint/mlx-community/Qwen3.6-35B-A3B-6bit',
            'pi on gemini': 'gemini-3.6-flash',
        }
        for runtime, model in models.items():
            with self.subTest(runtime=runtime):
                res = self._parse(_dialects(CLAIM)[runtime.split()[0]], model)
                self.assertEqual(res.status, 'NOTHING_TO_CHANGE')
                self.assertEqual(res.notes, f'Nothing to change: {REASON}')
                self.assertEqual(res.files, [])
                self.assertEqual((res.error_kind, res.error_message), ('', ''))

    def test_placeholder_or_empty_reason_is_blocked(self):
        for notes in ('<what you checked>', '', '   '):
            with self.subTest(notes=notes):
                res = self._parse(_claim(notes).split('\n'))
                self.assertEqual(res.status, 'BLOCKED')
                self.assertNotIn('Nothing to change', res.notes)

    def test_zero_diff_without_a_claim_is_blocked(self):
        res = self._parse(['done, nothing printed'])
        self.assertEqual(res.status, 'BLOCKED')
        self.assertIn('no changes produced', res.notes)

    def test_claim_with_a_dirty_tree_keeps_the_work(self):
        _dirty(self.repo)
        res = self._parse(CLAIM.split('\n'))
        self.assertEqual(res.status, 'IMPLEMENTED')
        self.assertEqual(res.files, ['main.tsx'])
        self.assertNotEqual(_head(self.repo), self.base, 'the edit must be committed, not lost')

    def test_claim_with_an_infra_failure_is_blocked(self):
        failed = json.dumps(
            {'type': 'result', 'is_error': True, 'api_error_status': 401, 'result': 'bad key'},
            separators=(',', ':'),
        )
        res = self._parse([*CLAIM.split('\n'), failed])
        self.assertEqual(res.status, 'BLOCKED')
        self.assertEqual(res.error_kind, 'infra')


class TheChainEndsItDone(unittest.TestCase):
    def setUp(self):
        self.repo = _repo()
        self.notes = []
        self.retries = []

    def _run(self, text, dirty=False):
        def worker(ticket, ctx, cwd, *a, **kw):
            base = _head(cwd)
            if dirty:
                _dirty(cwd)
            return main._parse_worker_result(text.split('\n'), cwd, ticket, base)

        def retry(result, *a, **kw):
            self.retries.append(result.status)
            return result

        def patch(tid, status, *a, note=None, **kw):
            self.notes.append((status, note))

        shared = main.SharedState()
        with _Drive(
            _run_worker=worker,
            _retry_blocked_ticket=retry,
            _patch_ticket_status=patch,
        ) as d:
            main.run_chain(['T-1'], _batch(self.repo), shared)
        return shared, d.seen

    def test_explicit_claim_on_a_clean_tree_is_done_with_the_note(self):
        base = _head(self.repo)
        shared, seen = self._run(CLAIM)
        self.assertEqual(shared.done_ids, ['T-1'])
        self.assertEqual(shared.blocked_ids, [])
        self.assertEqual(self.notes, [('done', f'Nothing to change: {REASON}')])
        self.assertEqual(self.retries, [], 'no re-roll, no fast path')
        self.assertEqual(seen['gate'], [], 'nothing to build')
        self.assertEqual(seen['bughunter'], [], 'nothing to review')
        self.assertEqual(_head(self.repo), base, 'nothing is committed')

    def test_placeholder_reason_takes_the_blocked_ladder(self):
        shared, _ = self._run(_claim('<what you checked>'))
        self.assertEqual(self.retries, ['BLOCKED'])
        self.assertEqual(shared.blocked_ids, ['T-1'])

    def test_zero_diff_without_a_claim_takes_the_blocked_ladder(self):
        shared, _ = self._run('all good')
        self.assertEqual(self.retries, ['BLOCKED'])
        self.assertEqual(shared.blocked_ids, ['T-1'])

    def test_claim_with_a_dirty_tree_is_implemented_and_reviewed(self):
        base = _head(self.repo)
        shared, seen = self._run(CLAIM, dirty=True)
        self.assertEqual(self.retries, [])
        self.assertEqual(shared.done_ids, ['T-1'])
        self.assertEqual(shared.ticket_files['T-1'], ['main.tsx'])
        self.assertTrue(seen['bughunter'], 'real edits still go through review')
        self.assertNotEqual(_head(self.repo), base)


if __name__ == '__main__':
    unittest.main()


class TheJobOfANothingToChangeTicketIsDone(unittest.TestCase):
    """The ticket read done while its job read `failed` with a blank error: no commits was
    taken for an aborted run. A job whose every ticket ended done is done, and delivers
    nothing (a pull request with no commits would fail and demote it)."""

    def status(self, done, blocked, commits, ended=False):
        result = main.BatchResult(done=done, blocked=blocked)
        return main._nochange.job_status(result, commits, ended, 7, 'feat/x-j7')

    def test_every_ticket_done_with_no_commits_is_a_done_job(self):
        self.assertEqual(self.status(['T-1'], [], 0), 'done')

    def test_no_commits_and_a_blocked_ticket_is_still_failed(self):
        self.assertEqual(self.status([], ['T-1'], 0), 'failed')
        self.assertEqual(self.status(['T-1'], ['T-2'], 0), 'failed')

    def test_commits_are_done_and_a_stop_is_not(self):
        self.assertEqual(self.status(['T-1'], [], 2), 'done')
        self.assertEqual(self.status(['T-1'], [], 2, ended=True), 'failed')
        self.assertEqual(self.status(['T-1'], [], 0, ended=True), 'failed')

    def test_nothing_to_deliver_pushes_nothing_and_stays_done(self):
        with unittest.mock.patch.object(main, '_write_askpass_script') as push:
            got = main._delivery_mod.deliver_to_github(
                status='done', branch='feat/x-j7', worktree_path='/nope', data={},
                ticket_ids=['T-1'], delivery_mode='pr', is_local_delivery=False, pr_base='main',
                has_github_creds=True, cred_github_token='t', cred_github_repo='o/r',
                cred_default_branch='main', nothing_to_deliver=True,
            )  # fmt: skip
        self.assertEqual((got[0], got[2], got[3]), ('done', None, ''))
        push.assert_not_called()
