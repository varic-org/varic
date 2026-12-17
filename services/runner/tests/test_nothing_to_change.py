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


DONE_CLAIM = '<<<RESULT>>>\n{"status":"IMPLEMENTED","files":["main.tsx"],"notes":"done"}\n<<<END>>>'
OPENROUTER = 'openrouter/qwen/qwen3.7-flash'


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
            'claude': 'claude-sonnet-5-5',
            'codex': 'gpt-6.2-sol',
            'pi': 'endpoint/mlx-community/Qwen3.6-35B-A3B-6bit',
            'pi on gemini': 'gemini-4-hydrogen',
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

    def test_implemented_claim_on_a_clean_tree_is_blocked_on_every_runtime(self):
        """Seen in prod on an OpenRouter model: two tickets "done", zero edits."""
        models = {'claude': 'claude-sonnet-5-5', 'codex': 'gpt-6.2-sol', 'pi': OPENROUTER}
        for runtime, model in models.items():
            with self.subTest(runtime=runtime):
                res = self._parse(_dialects(DONE_CLAIM)[runtime], model)
                self.assertEqual(res.status, 'BLOCKED')
                self.assertEqual(res.error_kind, 'agent')
                self.assertIn('said it implemented this, but no file changed', res.notes)
                self.assertEqual(res.files, [])

    def test_a_failed_commit_on_behalf_is_blocked_infra_not_retried(self):
        _dirty(self.repo)
        with unittest.mock.patch.object(
            main,
            '_commit_uncommitted_work',
            return_value=('', ('infra', main._nochange.UNSAVED + 'fatal: index.lock exists')),
        ):
            res = self._parse(_dialects(DONE_CLAIM)['pi'], OPENROUTER)
        self.assertEqual(res.status, 'BLOCKED')
        self.assertEqual(res.error_kind, 'infra', 'infra: not retried')
        self.assertIn('could not be committed', res.notes)
        self.assertEqual(_head(self.repo), self.base)
        self.assertTrue(
            subprocess.run(
                ['git', '-C', self.repo, 'status', '--porcelain'], capture_output=True, text=True
            ).stdout.strip()
        )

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

    def _ladder(self, *rerolls):
        """The real retry ladder: the first attempt claims done with no edit, each re-roll
        prints the next of `rerolls`, and the forced fast path changes nothing."""
        texts = [DONE_CLAIM, *rerolls]

        def worker(ticket, ctx, cwd, *a, **kw):
            base = _head(cwd)
            ticket = {**ticket, '_model': OPENROUTER}
            return main._parse_worker_result(_dialects(texts.pop(0))['pi'], cwd, ticket, base)

        fast = unittest.mock.Mock(return_value=None)
        shared = main.SharedState()
        with _Drive(
            _run_worker=worker,
            _run_fast_path=fast,
            _relevant_files=lambda *a, **kw: [('main.tsx', 1)],
            _patch_ticket_status=lambda tid, status, *a, note=None, **kw: self.notes.append(
                (status, note)
            ),
        ):
            main.run_chain(['T-1'], _batch(self.repo), shared)
        return shared, fast

    def test_implemented_claim_with_no_edit_rerolls_fast_paths_then_blocks(self):
        shared, fast = self._ladder(DONE_CLAIM)
        self.assertEqual(shared.done_ids, [])
        self.assertEqual(shared.blocked_ids, ['T-1'])
        fast.assert_called_once()
        self.assertNotIn('done', [s for s, _ in self.notes])

    def test_a_reroll_that_proves_nothing_to_change_is_done(self):
        shared, fast = self._ladder(CLAIM)
        self.assertEqual(shared.done_ids, ['T-1'])
        fast.assert_not_called()
        self.assertIn(('done', f'Nothing to change: {REASON}'), self.notes)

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


class AReRollThatCannotSaveItsEditsKeepsThem(unittest.TestCase):
    """Bughunter gap: the ladder's infra fail-fast checks only the FIRST attempt. A re-roll
    that wrote edits the runner could not commit (BLOCKED/infra, UNSAVED) must not then be
    reset + fast-pathed -- that is the exact reset nochange.reason exists to prevent."""

    def test_unsaved_reroll_is_not_reset_or_fast_pathed(self):
        repo = _repo()
        calls = []

        def worker(ticket, ctx, cwd, *a, **kw):
            base = _head(cwd)
            calls.append(base)
            if len(calls) == 2:
                _dirty(cwd)
            return main._parse_worker_result(
                _dialects(DONE_CLAIM)['pi'], cwd, {**ticket, '_model': OPENROUTER}, base
            )

        fast = unittest.mock.Mock(return_value=None)
        with (
            unittest.mock.patch.object(
                main,
                '_commit_uncommitted_work',
                return_value=('', ('infra', main._nochange.UNSAVED + 'fatal: index.lock exists')),
            ),
            _Drive(
                _run_worker=worker,
                _run_fast_path=fast,
                _relevant_files=lambda *a, **kw: [('main.tsx', 1)],
                _patch_ticket_status=lambda *a, **kw: None,
            ),
        ):
            first = worker({'id': 'T-1', 'raw_markdown': 'x'}, '', repo)
            res = main._retry_blocked_ticket(
                first, {'id': 'T-1'}, '', repo, '', '', None, OPENROUTER
            )
        self.assertEqual(len(calls), 2)
        self.assertEqual(res.error_kind, 'infra', res.notes)
        fast.assert_not_called()
        dirty = subprocess.run(
            ['git', '-C', repo, 'status', '--porcelain'], capture_output=True, text=True
        ).stdout
        self.assertTrue(dirty.strip(), 'the re-roll edits were wiped by _reset_tree')
