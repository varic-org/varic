"""A failed commit is read from git's trace2 events, never from its wording.

A hook that failed is the repo's verdict on the AI's change: the AI fixes it and commits
again, edits kept. A commit-msg hook (commitlint) refusing the runner's `KEY subject` retries
once with the AI's own message and a `Refs: KEY` trailer. Git failing with no hook failed, a
hook that cannot run (126/127), or no evidence at all is the machine's: infra, not retried.

Run: cd services && python3 -m unittest runner.tests.test_worktree_home_commit
"""

import json
import os
import shutil
import unittest
from unittest import mock

from runner import main
from runner.tests.test_worktree_home import V8_HOOK, Base, git, write

fastpath = main._fastpath_mod
COMMITLINT = (
    'grep -qE "^(feat|fix|chore)(\\(.+\\))?: " "$1" || '
    '{ echo "subject must be type: subject" >&2; exit 1; }\n'
)
REJECT = 'echo "lint: Login.tsx:3 Missing semicolon" >&2\nexit 1\n'
MARKER = json.dumps({
    'type': 'message_end',
    'message': {'role': 'assistant', 'content': [{'type': 'text', 'text':
        '<<<RESULT>>>\n{"status":"IMPLEMENTED","files":["a.txt"],"notes":"done"}\n<<<END>>>'}]},
})  # fmt: skip
MODEL = 'openrouter/moonshotai/kimi-k2'
TICKET = {'id': 'T-1', 'title': 'Add login', 'raw_markdown': 'x', '_model': MODEL,
          '_commit_prefix': 'PROJ-1'}  # fmt: skip


def hook(repo, name, body):
    write(f'{repo}/.husky/{name}', V8_HOOK + body)
    git(repo, 'add', '-A')
    git(repo, 'commit', '-qm', f'chore: {name}', '--no-verify')


class Classify(unittest.TestCase):
    """The trace2 table, row by row."""

    def ev(self, code, name='pre-commit'):
        return [{'event': 'child_start', 'child_id': 0, 'child_class': 'hook', 'hook_name': name},
                {'event': 'child_exit', 'child_id': 0, 'code': code}]  # fmt: skip

    def test_rows(self):
        c = main._worktree_home._classify
        self.assertEqual(c([], 0, ''), ('', ''))
        self.assertEqual(c(self.ev(1), None, ''), ('infra', ''), 'timeout')
        self.assertEqual(c([], 1, 'x'), ('infra', ''), 'no evidence: never the AI')
        self.assertEqual(c([{'event': 'exit', 'code': 128}], 128, 'index.lock'), ('infra', ''))
        self.assertEqual(c(self.ev(1), 1, 'eslint'), ('agent', 'pre-commit'))
        self.assertEqual(c(self.ev(1, 'commit-msg'), 1, ''), ('agent', 'commit-msg'))
        self.assertEqual(c(self.ev(127), 1, 'lint-staged: not found'), ('infra', 'pre-commit'))
        self.assertEqual(c(self.ev(126), 1, ''), ('infra', 'pre-commit'))
        self.assertEqual(c(self.ev(1), 1, "Module not found: Can't resolve './Logn'"),
                         ('agent', 'pre-commit'))  # fmt: skip


class Commits(Base):
    def test_nested_git_in_a_hook_is_not_the_commits_evidence(self):
        hook(self.repo, 'pre-commit', 'git rev-parse --verify nope >/dev/null 2>&1; exit 0\n')
        wt = self.worktree()
        write(f'{wt}/a.txt', '2\n', 0o644)
        git(wt, 'add', '-A')
        rc, _out, events = main._worktree_home.traced(['commit', '-qm', 'feat: x'], wt)
        self.assertEqual(rc, 0)
        self.assertTrue(events)
        self.assertFalse([e for e in events if '/' in e.get('sid', '')], 'top level only')

    def test_a_hook_rejection_is_the_ais_with_the_tail_merged_in_order(self):
        hook(self.repo, 'pre-commit', 'echo "' + 'x' * 2000 + '"\n' + REJECT)
        head, kind, name, out = self.commit(self.worktree())
        self.assertEqual((head, kind, name), ('', 'agent', 'pre-commit'))
        self.assertTrue(out.endswith('Missing semicolon'), out[-80:])

    def test_the_board_keeps_the_end_of_a_long_hook_rejection(self):
        hook(self.repo, 'pre-commit', 'echo "' + 'x' * 2000 + '"\necho ERROR-MARKER >&2\nexit 1\n')
        _head, kind, name, out = self.commit(self.worktree())
        note = main._nochange.commit_failed(kind, name, out)[1]
        with mock.patch.object(main.requests, 'patch') as patch:
            main._patch_ticket_status('T-1', 'blocked', 'http://x', {}, note=note)
        sent = patch.call_args.kwargs['json']['last_run_note']
        self.assertLessEqual(len(sent), 600)
        self.assertTrue(sent.startswith(main._nochange.HOOK[:20]), sent[:40])
        self.assertTrue(sent.endswith('ERROR-MARKER'), sent[-40:])

    def test_a_missing_tool_is_infra(self):
        hook(self.repo, 'pre-commit', 'lint-staged-nope\n')
        self.assertEqual(self.commit(self.worktree())[1], 'infra')

    def test_a_dot_git_hooks_manager_rejecting_is_the_ais(self):
        git(self.repo, 'config', '--unset', 'core.hooksPath')
        write(f'{self.repo}/.git/hooks/pre-commit', '#!/bin/sh\necho "ruff: E501" >&2\nexit 1\n')
        self.assertEqual(self.commit(self.worktree())[1:3], ('agent', 'pre-commit'))


class CommitMsg(Base):
    def setUp(self):
        super().setUp()
        hook(self.repo, 'commit-msg', COMMITLINT)
        self.wt = self.worktree()
        write(f'{self.wt}/a.txt', '2\n', 0o644)

    def test_the_runners_message_refused_retries_with_the_ais_and_a_refs_trailer(self):
        head, failed = main._commit_uncommitted_work(self.wt, TICKET, 'feat: add login')
        self.assertTrue(head, failed)
        body = git(self.wt, 'log', '-1', '--format=%B').stdout
        self.assertIn('feat: add login', body)
        self.assertIn('Refs: PROJ-1', body)

    def test_no_ai_message_is_blocked_for_a_message_and_the_reroll_asks_for_one(self):
        head, failed = main._commit_uncommitted_work(self.wt, TICKET)
        self.assertEqual(head, '')
        self.assertEqual(failed[0], 'agent')
        self.assertIn('rejected the message', failed[1])
        res = main.WorkerResult(ticket=TICKET, status='BLOCKED', files=[], notes=failed[1],
                                metrics={}, error_kind='agent', error_message=failed[1])  # fmt: skip
        self.assertIn('"commit_message"', main._nochange.redo(res, ''))

    def test_the_ais_message_refused_too_is_still_the_ais(self):
        head, failed = main._commit_uncommitted_work(self.wt, TICKET, 'add login')
        self.assertEqual((head, failed[0]), ('', 'agent'))
        self.assertIn('subject must be type', failed[1])

    def test_parse_worker_result_passes_the_ais_message(self):
        base = git(self.wt, 'rev-parse', 'HEAD').stdout.strip()
        marker = MARKER.replace(
            '\\"notes\\":\\"done\\"',
            '\\"notes\\":\\"done\\",\\"commit_message\\":\\"feat: login\\"',
        )
        res = main._parse_worker_result([marker], self.wt, TICKET, base)
        self.assertEqual(res.status, 'IMPLEMENTED', res.notes)


class Locks(Base):
    """Units share a clone but not /tmp (PrivateTmp): to unit B, unit A's live worktree looks
    gone, so B's `git worktree prune` must not deregister it."""

    def registered(self):
        return git(self.repo, 'worktree', 'list', '--porcelain').stdout

    def gone(self, name, reason):
        wt = self.worktree(name)
        git(self.repo, 'worktree', 'unlock', wt)
        git(self.repo, 'worktree', 'lock', '--reason', reason, wt)
        shutil.rmtree(wt)
        return wt

    def sweep(self, tag):
        with mock.patch.dict(os.environ, {'VARIC_TAG': tag}):
            main._worktree_home.unlock_dead(self.repo)
        git(self.repo, 'worktree', 'prune')

    def test_a_new_worktree_is_locked(self):
        self.worktree('varic-worktree-a0')
        self.assertIn(f'locked varic tag= pid={os.getpid()}', self.registered())

    def test_a_live_other_units_worktree_survives_a_prune(self):
        wt = self.gone('varic-worktree-a1', f'varic tag=-w1 pid={os.getpid()}')
        self.sweep('-w2')
        self.assertIn(wt, self.registered())

    def test_a_dead_units_worktree_is_pruned(self):
        wt = self.gone('varic-worktree-a2', 'varic tag=-w1 pid=999999')
        self.sweep('-w2')
        self.assertNotIn(wt, self.registered())

    def test_this_units_own_gone_worktree_is_pruned(self):
        wt = self.gone('varic-worktree-a3', f'varic tag=-w2 pid={os.getpid()}')
        self.sweep('-w2')
        self.assertNotIn(wt, self.registered())

    def test_the_runner_removes_its_locked_worktree(self):
        wt = self.worktree('varic-worktree-a4')
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)  # main._git acts on the cwd, the repo
        main._attach_mod._remove(wt)
        self.assertNotIn(wt, self.registered())


class Merges(Base):
    def branch(self, wt, name, text):
        git(wt, 'checkout', '-q', '-b', name)
        write(f'{wt}/b-{name}.txt', text, 0o644)
        git(wt, 'add', '-A')
        git(wt, 'commit', '-qm', f'feat: {name}', '--no-verify')
        git(wt, 'checkout', '-q', '-')

    def test_commit_msg_refusing_the_merge_message_retries_with_the_branch_subject(self):
        hook(self.repo, 'commit-msg', COMMITLINT)
        run = self.worktree()
        self.branch(run, 't1', 'x\n')
        write(f'{run}/c.txt', 'diverge\n', 0o644)
        git(run, 'add', '-A')
        git(run, 'commit', '-qm', 'feat: diverge', '--no-verify')
        self.assertEqual(main._worktree_home.merge(run, 't1'), (True, ''))
        self.assertEqual(git(run, 'log', '-1', '--format=%s').stdout.strip(), 'feat: t1')

    def test_a_hook_refusing_the_merge_is_not_a_conflict(self):
        hook(self.repo, 'pre-merge-commit', REJECT)
        run = self.worktree()
        self.branch(run, 't2', 'x\n')
        write(f'{run}/c.txt', 'diverge\n', 0o644)
        git(run, 'add', '-A')
        git(run, 'commit', '-qm', 'feat: diverge', '--no-verify')
        merged, refused = main._worktree_home.merge(run, 't2')
        self.assertFalse(merged)
        self.assertIn('pre-merge-commit hook rejected the merge', refused)

    def test_a_conflict_is_the_conflict_path(self):
        run = self.worktree()
        self.branch(run, 't3', 'theirs\n')
        write(f'{run}/b-t3.txt', 'ours\n', 0o644)
        git(run, 'add', '-A')
        git(run, 'commit', '-qm', 'feat: ours', '--no-verify')
        self.assertEqual(main._worktree_home.merge(run, 't3'), (False, ''))
        self.assertEqual(git(run, 'status', '--porcelain').stdout, '', 'aborted')


class TheLadder(Base):
    def setUp(self):
        super().setUp()
        hook(self.repo, 'pre-commit', REJECT)
        self.wt = self.worktree()
        self.base = git(self.wt, 'rev-parse', 'HEAD').stdout.strip()
        write(f'{self.wt}/a.txt', 'edited\n', 0o644)

    def test_the_reroll_is_told_and_keeps_the_edits(self):
        first = main._parse_worker_result([MARKER], self.wt, TICKET, self.base)
        self.assertEqual((first.status, first.error_kind), ('BLOCKED', 'agent'))
        seen = []

        def worker(ticket, ctx, cwd, *a, context_pack='', **kw):
            with open(os.path.join(cwd, 'a.txt')) as f:
                seen.extend([context_pack, f.read()])
            return first

        with (
            mock.patch.object(main, '_run_worker', worker),
            mock.patch.object(main, '_relevant_files', lambda *a, **k: []),
        ):
            main._retry_blocked_ticket(first, TICKET, '', self.wt, '', '', None, MODEL)
        self.assertIn('Missing semicolon', seen[0])
        self.assertIn('--no-verify', seen[0])
        self.assertEqual(seen[1], 'edited\n')

    def test_a_fast_path_commit_the_hook_refuses_is_never_implemented(self):
        with (
            mock.patch.object(main, 'run_model', return_value=mock.Mock(lines=[])),
            mock.patch.object(main, 'assistant_text_for', return_value='ops'),
            mock.patch.object(main, '_metrics_for', return_value={}),
            mock.patch.object(main._degenerate, 'answer_failure', return_value=''),
            mock.patch.object(fastpath, '_parse_fast_path_ops', return_value=[{'op': 'x'}]),
            mock.patch.object(fastpath, '_apply_fast_path_ops', return_value=True),
        ):
            res = fastpath._run_fast_path(TICKET, self.wt, [], MODEL, {})
        self.assertEqual((res.status, res.error_kind, res.files), ('BLOCKED', 'agent', []))
        self.assertIn('Missing semicolon', res.notes)
        self.assertEqual(git(self.wt, 'rev-parse', 'HEAD').stdout.strip(), self.base)


if __name__ == '__main__':
    unittest.main()
