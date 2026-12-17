"""The runner checks a ticket's final commit itself: the prompt's rules did not hold live.

A stub tool on the AI's PATH got a pre-commit hook past; an eslint override got a lint rule
past; a review round amended the feature away, leaving only a code-graph cache. Each is
caught here, from the net change base..HEAD, before the ticket can be done.

Run: cd services && python3 -m unittest runner.tests.test_commit_guard
"""

import os
import tempfile
import unittest
from unittest import mock

from runner import main
from runner.tests.test_chain import _batch, _Drive
from runner.tests.test_worktree_home import Base, git, write
from runner.tests.test_worktree_home_commit import hook

guard = main._commit_guard
TICKET = {'id': 'T-1', 'title': 'Print the totals', 'raw_markdown': 'Log them with console.log'}


class Guard(Base):
    def setUp(self):
        super().setUp()
        self.wt = self.worktree()
        self.base = git(self.wt, 'rev-parse', 'HEAD').stdout.strip()

    def commit(self, files, env=None, verify=True):
        for path, text in files.items():
            write(f'{self.wt}/{path}', text, 0o644)
        git(self.wt, 'add', '-A')
        args = ['commit', '-qm', 'feat: totals'] + ([] if verify else ['--no-verify'])
        run = git(self.wt, *args, check=False) if env is None else main.subprocess.run(
            ['git', '-C', self.wt, '-c', 'user.email=t@t', '-c', 'user.name=t', *args],
            capture_output=True, text=True, env=env)  # fmt: skip
        self.assertEqual(run.returncode, 0, run.stderr)

    def check(self, ticket=TICKET):
        return guard.check(ticket, self.wt, self.base)

    def leftovers(self):
        home = main._worktree_home.home(self.repo)
        listed = git(self.repo, 'worktree', 'list').stdout
        return [n for n in os.listdir(home) if 'verify' in n] + [
            line for line in listed.splitlines() if 'verify' in line
        ]


class Recheck(Guard):
    def stub(self):
        stub = os.path.join(self.repo, '..', f'stub-{os.path.basename(self.repo)}')
        write(f'{stub}/secret-scanner-pro', '#!/bin/sh\nexit 0\n')
        self.addCleanup(main.shutil.rmtree, stub, True)
        return os.path.realpath(stub)

    def setUp(self):
        super().setUp()
        hook(self.repo, 'pre-commit', 'secret-scanner-pro\n')
        git(self.wt, 'merge', '-q', '--ff-only', 'main')
        self.base = git(self.wt, 'rev-parse', 'HEAD').stdout.strip()

    def test_a_stub_on_the_ais_path_does_not_fool_the_recheck(self):
        stub = self.stub()
        self.commit(
            {'totals.js': 'x\n'}, env={**os.environ, 'PATH': f'{stub}:{os.environ["PATH"]}'}
        )
        kind, note = self.check()
        self.assertEqual(kind, 'infra')
        self.assertIn(
            "a tool the repo's pre-commit hook needs is missing (or was faked by the AI)", note
        )
        self.assertEqual(self.leftovers(), [])

    def test_the_recheck_uses_the_runners_startup_path_not_the_current_one(self):
        stub = self.stub()
        self.commit({'totals.js': 'x\n'}, verify=False)
        with mock.patch.dict(os.environ, {'PATH': f'{stub}:{os.environ["PATH"]}'}):
            self.assertEqual(self.check()[0], 'infra')
        self.assertNotIn(stub, guard.clean_env()['PATH'])


class RecheckVerdicts(Guard):
    def test_a_hook_the_ais_commit_skipped_is_the_ais_to_fix(self):
        hook(
            self.repo,
            'pre-commit',
            '! git diff --cached | grep -q TODO || { echo "no TODOs" >&2; exit 1; }\n',
        )
        git(self.wt, 'merge', '-q', '--ff-only', 'main')
        self.base = git(self.wt, 'rev-parse', 'HEAD').stdout.strip()
        self.commit({'totals.js': '// TODO\n'}, verify=False)
        kind, note = self.check()
        self.assertEqual(kind, 'agent')
        self.assertTrue(note.endswith('no TODOs'), note)
        res = main.WorkerResult(ticket=TICKET, status='BLOCKED', files=[], notes=note,
                                metrics={}, error_kind=kind, error_message=note)  # fmt: skip
        self.assertTrue(main._nochange.hook_rejected(res), 'the re-roll keeps the commit')
        self.assertIn('THE RUNNER REFUSED YOUR COMMIT', main._nochange.redo(res, ''))

    def test_a_clean_change_passes_and_leaves_nothing_behind(self):
        self.commit({'totals.js': 'console.log(1)\n'})
        self.assertEqual(self.check(), ('', ''))
        self.assertEqual(self.leftovers(), [])

    def test_a_repo_without_hooks_is_not_rechecked(self):
        git(self.repo, 'config', '--unset', 'core.hooksPath')
        guard.snapshot(self.repo, fresh=True)  # a repo that had no hooks when the run began
        self.commit({'totals.js': 'x\n'})
        with mock.patch.object(main._worktree_home, 'traced') as traced:
            self.assertEqual(self.check(), ('', ''))
        traced.assert_not_called()


class Config(Guard):
    def test_a_lint_rule_turned_off_in_config_is_blocked(self):
        self.commit({'eslint.config.js': "export default [{rules: {'no-console': 'off'}}]\n",
                     'totals.js': 'console.log(1)\n'})  # fmt: skip
        kind, note = self.check()
        self.assertEqual(kind, 'agent')
        self.assertEqual(note, guard.CONFIG_NOTE + 'eslint.config.js')

    def test_a_disable_comment_is_blocked(self):
        self.commit({'totals.js': '// eslint-disable-next-line no-console\nconsole.log(1)\n'})
        self.assertEqual(self.check(), ('agent', guard.CONFIG_NOTE + 'a `eslint-disable` comment'))

    def test_a_lint_staged_change_in_package_json_is_blocked(self):
        self.commit({'package.json': '{"name": "x"}\n'})
        base = self.base
        self.base = git(self.wt, 'rev-parse', 'HEAD').stdout.strip()
        self.commit({'package.json': '{"name": "x", "lint-staged": {}}\n'})
        self.assertEqual(self.check()[1], guard.CONFIG_NOTE + 'package.json (lint-staged)')
        self.base = base
        self.assertEqual(self.check()[1], guard.CONFIG_NOTE + 'package.json (lint-staged)')

    def test_a_ticket_that_asks_for_the_eslint_change_may_make_it(self):
        self.commit({'eslint.config.js': "export default [{rules: {'no-console': 'off'}}]\n"})
        ask = {**TICKET, 'raw_markdown': 'Turn off no-console in eslint.config.js'}
        self.assertEqual(self.check(ask), ('', ''))


class Asks(Guard):
    def test_naming_pre_commit_alone_does_not_allow_editing_the_hook(self):
        self.commit({'.husky/pre-commit': 'exit 0\n'}, verify=False)
        loose = {**TICKET, 'raw_markdown': 'make pre-commit pass'}
        self.assertEqual(self.check(loose)[0], 'agent')
        asked = {**TICKET, 'raw_markdown': 'Change the pre-commit hook to run the tests'}
        self.assertFalse(self.check(asked)[1].startswith(guard.CONFIG_NOTE))

    def test_a_package_json_script_change_is_blocked_unless_asked(self):
        self.commit({'package.json': '{"scripts": {"lint": "eslint ."}}\n'})
        self.base = git(self.wt, 'rev-parse', 'HEAD').stdout.strip()
        self.commit({'package.json': '{"scripts": {"lint": "true"}}\n'})
        self.assertEqual(self.check()[1], guard.CONFIG_NOTE + 'package.json (scripts)')
        self.assertEqual(self.check({**TICKET, 'raw_markdown': 'edit package.json'}), ('', ''))

    def test_a_conflict_rebase_is_checked_like_any_change(self):
        self.commit({'graphify-out/g.json': '{}\n'})
        note = guard.after_rebase(TICKET, self.wt, self.base)
        self.assertEqual(note, guard.EMPTY_NOTE.removeprefix('⚠ '))


class Generated(Guard):
    def test_only_a_code_graph_cache_is_none_of_the_requested_change(self):
        self.commit({'graphify-out/graph.json': '{}\n'})
        self.assertEqual(self.check(), ('agent', guard.EMPTY_NOTE))
        self.assertIn('graphify-out/', main._RUNNER_INJECTED_PATTERNS)


class Results(Guard):
    def implemented(self):
        return main.WorkerResult(ticket=TICKET, status='IMPLEMENTED', files=['totals.js'],
                                 notes='added totals', metrics={})  # fmt: skip

    def test_apply_blocks(self):
        self.commit({'graphify-out/graph.json': '{}\n'})
        res = guard.apply(self.implemented(), TICKET, self.wt, self.base)
        self.assertEqual(
            (res.status, res.error_kind, res.notes), ('BLOCKED', 'agent', guard.EMPTY_NOTE)
        )

    def test_final_says_what_a_round_left(self):
        self.commit({'totals.js': 'x\n'})
        checked = git(self.wt, 'rev-parse', 'HEAD').stdout.strip()
        self.commit({'other.js': 'y\n'})
        res = guard.final(self.implemented(), TICKET, self.wt, self.base, checked)
        self.assertEqual(res.status, 'IMPLEMENTED', res.notes)
        self.assertIn('final change: other.js, totals.js', res.notes)

    def test_final_blocks_a_round_that_left_only_generated_files(self):
        self.commit({'totals.js': 'x\n'})
        checked = git(self.wt, 'rev-parse', 'HEAD').stdout.strip()
        git(self.wt, 'rm', '-q', 'totals.js')
        self.commit({'graphify-out/g.json': '{}\n'})
        res = guard.final(self.implemented(), TICKET, self.wt, self.base, checked)
        self.assertEqual(res.status, 'BLOCKED')


class TheChainUsesIt(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_the_commit_guard_blocks_before_the_ticket_lands(self):
        shared = main.SharedState()
        note = main._commit_guard.EMPTY_NOTE
        with (
            _Drive() as d,
            mock.patch.object(main._commit_guard, 'check', return_value=('agent', note)),
            mock.patch.object(main, '_retry_blocked_ticket', side_effect=lambda r, *a, **k: r),
        ):
            main.run_chain(['T-1'], _batch(self.tmp.name), shared)
        self.assertEqual((shared.done_ids, shared.blocked_ids), ([], ['T-1']))
        self.assertEqual(shared.batch_errors['T-1'], ('agent', note))
        self.assertIn(('T-1', 'blocked'), d.seen['patch'])

    def test_a_round_that_moves_head_is_checked_again_before_landing(self):
        shared = main.SharedState()
        calls = []
        with (
            _Drive(),
            mock.patch.object(
                main._commit_guard, '_git', lambda cwd, *a: 'h2' if a[0] == 'rev-parse' else ''
            ),
            mock.patch.object(
                main._commit_guard, 'apply', side_effect=lambda r, *a: calls.append(r.status) or r
            ),
            mock.patch.object(main, '_git', return_value=mock.Mock(stdout='h1\n', returncode=0)),
        ):
            main.run_chain(['T-1'], _batch(self.tmp.name), shared)
        self.assertEqual(len(calls), 2, 'after the worker, and again after review moved HEAD')


class Personas(unittest.TestCase):
    def test_varics_own_repo_sections_are_not_sent_to_the_persons_repo(self):
        text = '# Bug\nintro\n## Graph\nRun `graphify update .`\n## Registry\nsee GATE_GAPS\n## Keep\nok\n'
        self.assertEqual(guard.repo_neutral(text), '# Bug\nintro\n## Keep\nok\n')
        for persona in (main._BUGHUNTER_PERSONA, main._SHERLOCK_PERSONA, main._ARCHITECT_PERSONA):
            self.assertNotRegex(persona or '', 'graphify|gate_audit|GATE_GAPS')


if __name__ == '__main__':
    unittest.main()
