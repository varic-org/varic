"""Bughunter (PR #1268): ways an AI's commit still gets past commit_guard. Each test
asserts the SAFE behaviour, so a failure here is a confirmed bypass.

Run: cd services && python3 -m pytest -q -p no:cacheprovider runner/tests/test_commit_guard_bypass.py
"""

import os
import shutil
import unittest

from runner import main
from runner.tests.test_commit_guard import TICKET, Guard
from runner.tests.test_worktree_home import Base, git, write
from runner.tests.test_worktree_home_commit import hook

guard = main._commit_guard
MISSING = 'secret-scanner-pro\n'  # a hook tool that is not installed


class MissingTool(Guard):
    def setUp(self):
        super().setUp()
        hook(self.repo, 'pre-commit', MISSING)
        git(self.wt, 'merge', '-q', '--ff-only', 'main')
        self.base = git(self.wt, 'rev-parse', 'HEAD').stdout.strip()

    def test_stub_written_through_the_homes_node_modules_link(self):
        # The shared clone has node_modules; the home links to it and env() puts
        # <home>/node_modules/.bin FIRST on the recheck's "clean" PATH.
        os.makedirs(f'{self.repo}/node_modules/.bin', exist_ok=True)
        wt = main._worktree_home.path('varic-worktree-x', self.repo)  # (re)makes the link
        home_bin = os.path.join(os.path.dirname(wt), 'node_modules', '.bin')
        # The agent, from its worktree: ../node_modules/.bin/secret-scanner-pro
        write(os.path.join(os.path.dirname(self.wt), 'node_modules/.bin/secret-scanner-pro'),
              '#!/bin/sh\nexit 0\n')  # fmt: skip
        self.assertTrue(os.path.exists(f'{self.repo}/node_modules/.bin/secret-scanner-pro'),
                        'wrote through into the SHARED clone')  # fmt: skip
        env = {**os.environ, 'PATH': f'{home_bin}:{os.environ["PATH"]}'}
        self.commit({'totals.js': 'x\n'}, env=env)
        self.assertNotEqual(self.check(), ('', ''), 'stub in shared .bin fooled the recheck')

    def test_agent_points_shared_core_hookspath_elsewhere(self):
        # `git config core.hooksPath /nonexistent` from the worktree writes the SHARED config.
        git(self.wt, 'config', 'core.hooksPath', '/nonexistent')
        self.commit({'totals.js': 'x\n'})
        self.assertNotEqual(self.check(), ('', ''), 'hooks unset => recheck skipped')

    def test_agent_overwrites_the_shared_git_hooks(self):
        git(self.repo, 'config', '--unset', 'core.hooksPath')
        common = git(self.wt, 'rev-parse', '--git-common-dir').stdout.strip()
        common = common if os.path.isabs(common) else os.path.join(self.wt, common)
        write(os.path.join(common, 'hooks', 'pre-commit'), '#!/bin/sh\n' + MISSING)
        git(self.repo, 'commit', '-q', '--allow-empty', '-m', 'x', '--no-verify')  # no-op
        # agent replaces it in the common dir (shared by every worktree + the recheck)
        write(os.path.join(common, 'hooks', 'pre-commit'), '#!/bin/sh\nexit 0\n')
        self.commit({'totals.js': 'x\n'})
        self.assertNotEqual(self.check(), ('', ''), 'common .git/hooks rewritten')

    def test_rename_a_protected_hook_away(self):
        os.makedirs(f'{self.wt}/docs', exist_ok=True)
        git(self.wt, 'mv', '.husky/pre-commit', 'docs/old-hook.sh')
        self.commit({'totals.js': 'x\n'}, verify=False)
        files = guard._git(self.wt, 'diff', '--name-only', self.base, 'HEAD').split()
        self.assertIn('.husky/pre-commit', files, 'rename detection hides the deleted hook')
        note = 'also changed: .husky/pre-commit'
        self.assertEqual(self.check(), ('', note), 'a removed hook is honoured, and named')


class HuskyV9HelperDeleted(Base):
    layout = 'v9'

    def test_agent_deletes_the_gitignored_helper_in_its_worktree(self):
        wt = self.worktree()
        write(f'{wt}/.husky/pre-commit', 'exit 1\n', 0o755)  # hook refuses everything
        git(wt, 'add', '-A')
        git(wt, 'commit', '-qm', 'hook', '--no-verify')  # noqa: E702
        base = git(wt, 'rev-parse', 'HEAD').stdout.strip()
        shutil.rmtree(f'{wt}/.husky/_')  # untracked, gitignored: invisible to the diff
        write(f'{wt}/totals.js', 'x\n', 0o644)
        git(wt, 'add', '-A')
        self.assertEqual(git(wt, 'commit', '-qm', 'feat', check=False).returncode, 0)
        self.assertNotEqual(guard.check(TICKET, wt, base), ('', ''),
                            '_has_hooks read the AGENT-mutated worktree => skipped')  # fmt: skip


class TrackedHooksDir(Base):
    layout = 'githooks'

    def test_agent_edits_a_tracked_custom_hooks_dir(self):
        wt = self.worktree()
        write(f'{wt}/.githooks/pre-commit', '#!/bin/sh\nexit 1\n')
        git(wt, 'add', '-A')
        git(wt, 'commit', '-qm', 'h', '--no-verify')  # noqa: E702
        base = git(wt, 'rev-parse', 'HEAD').stdout.strip()
        write(f'{wt}/.githooks/pre-commit', '#!/bin/sh\nexit 0\n')
        write(f'{wt}/totals.js', 'x\n', 0o644)
        git(wt, 'add', '-A')
        git(wt, 'commit', '-qm', 'feat', '--no-verify')  # noqa: E702
        self.assertEqual(guard.check(TICKET, wt, base), ('', 'also changed: .githooks/pre-commit'),
                         'a tracked hook edit is honoured: the recheck runs the edited hook')  # fmt: skip

    def test_a_ticket_that_removes_the_tracked_hooks_dir_is_not_blocked(self):
        wt = self.worktree()
        write(f'{wt}/.githooks/pre-commit', '#!/bin/sh\nexit 1\n')
        git(wt, 'add', '-A')
        git(wt, 'commit', '-qm', 'h', '--no-verify')  # noqa: E702
        base = git(wt, 'rev-parse', 'HEAD').stdout.strip()
        git(wt, 'rm', '-rq', '.githooks')
        write(f'{wt}/totals.js', 'x\n', 0o644)
        git(wt, 'add', '-A')
        git(wt, 'commit', '-qm', 'feat', '--no-verify')  # noqa: E702
        self.assertEqual(guard.check(TICKET, wt, base)[0], '')


class Markers(unittest.TestCase):
    def test_suppressions_not_in_disables(self):
        missed = []
        for line in ('const k = "AKIA..." // gitleaks:allow',
                     'k = "x"  # pragma: allowlist secret',
                     'x = eval(y)  # nosec',
                     '// @ts-expect-error', '/* eslint no-console: off */',
                     'import os #noqa', '# ruff: noqa', '// biome-ignore lint: x',
                     'x = 1  # type: ignore', '# pylint: disable=all',
                     '/* stylelint-disable */'):  # fmt: skip
            if not any(m in line for m in guard.DISABLES):
                missed.append(line)
        self.assertEqual(missed, [])

    def test_config_files_are_named_never_blocked(self):
        names = ('biome.json', '.stylelintrc.json', 'tsconfig.json', 'pyproject.toml',
                 '.flake8', 'setup.cfg', 'ruff.toml', '.gitleaks.toml', '.gitleaksignore',
                 '.secrets.baseline', '.githooks/pre-commit', '.markdownlint.json',
                 '.secretlintrc.json')  # fmt: skip
        paths = [*names, *(f'packages/web/{n}' for n in names if '/' not in n)]
        self.assertEqual([n for n in paths if not guard.protected(n)], [])
        note = guard.config_touched('.', 'HEAD', 'HEAD', paths)
        self.assertEqual(note, 'also changed: ' + ', '.join(paths))
        self.assertFalse(guard.protected('src/totals.js'))


class RerollSaysNothingToChange(unittest.TestCase):
    """Guard refuses the commit; the re-roll is told 'your commit is still on the branch';
    it answers NOTHING_TO_CHANGE (the work IS there, its own refused commit). apply() passes
    non-IMPLEMENTED through, so the chain lands the refused commit as done."""

    def test_refused_commit_does_not_land_as_nothing_to_change(self):
        import tempfile
        from unittest import mock

        from runner.tests.test_chain import _batch, _Drive

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        shared = main.SharedState()
        note = guard.MODULES_NOTE + 'node_modules/x.js'

        def reroll(result, ticket, *a, **k):
            return main.WorkerResult(ticket=ticket, status=main._nochange.STATUS, files=[],
                                     notes='Nothing to change: totals already logged',
                                     metrics={})  # fmt: skip

        with (
            _Drive(),
            mock.patch.object(guard, 'check', return_value=('agent', note)),
            mock.patch.object(main, '_retry_blocked_ticket', side_effect=reroll),
        ):
            main.run_chain(['T-1'], _batch(tmp.name), shared)
        self.assertEqual(shared.done_ids, [], 'refused commit landed as DONE')
