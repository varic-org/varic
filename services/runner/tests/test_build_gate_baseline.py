"""A build failure is blamed on a ticket only when the build worked before it.

The pipeline BUILT code and REVIEWED it and never RAN it: the worker is told not to run
build commands, and the deterministic gate fired only for preview-seeded tickets. So an
ordinary ticket was written, read by LLM review passes, and shipped — five tickets once
shipped a Firebase login whose CSS used `&`-nesting with no PostCSS config, which Review
found later BY READING. A build catches that definitively, in seconds, for no tokens.

Turning the gate on for every ticket is the easy half. The half that decides whether it
SURVIVES is the failure policy: a repo whose build is already red would fail every ticket
forever, and the gate would be switched off within a day. So a failure is baselined against
the pre-implementation head, and only blamed when the build was clean there.

These tests drive `_build_gate_baselined` with the underlying gate stubbed, because what is
under test is the BLAME RULE, not npm.
"""

import shutil
import unittest
from unittest.mock import patch

from runner import main as m

CLEAN, BROKEN = [], ['build failed: TS2304']
SKIPPED = []  # every skip branch returns an EMPTY fails list — that is the trap


class BlameRuleTest(unittest.TestCase):
    def _run(self, now, at_base, base_sha='a' * 40, worktree_ok=True, base_note='failed'):
        calls = []

        def fake_gate(cwd):
            calls.append(cwd)
            # The base call returns its NOTE too — the stub used to hard-code 'failed'
            # for both, which made the skip case impossible to express at all.
            return (now, 'failed') if len(calls) == 1 else (at_base, base_note)

        def fake_git(argv, **kw):
            # ARGV-AWARE. A stub that returns 0 for every git command answers questions it was
            # never asked — `_path_is_tracked` (`ls-files --error-unmatch`) then reports every
            # path as tracked, and the env-copy under test is silently skipped while the test
            # still claims to exercise it. (PR #451 review 4 flagged the blanket stub.)
            class R:
                stdout = ''
                returncode = 0

            r = R()
            if 'ls-files' in argv:
                r.returncode = 1  # nothing is tracked in these fixtures
            elif 'worktree' in argv and 'add' in argv:
                r.returncode = 0 if worktree_ok else 1
            return r

        with (
            patch.object(m, '_build_gate', side_effect=fake_gate),
            patch.object(m, '_git', side_effect=fake_git),
        ):
            return m._build_gate_baselined('/work', base_sha) + (calls,)

    def test_a_pass_never_builds_the_baseline(self):
        """The baseline costs a whole extra build, so it is only paid on failure."""
        with patch.object(m, '_build_gate', return_value=(CLEAN, 'passed')) as gate:
            fails, note = m._build_gate_baselined('/work', 'a' * 40)
        self.assertEqual(fails, [])
        self.assertEqual(gate.call_count, 1, 'the baseline was built for a passing gate')

    def test_broken_by_THIS_ticket_blocks(self):
        fails, note, _ = self._run(now=BROKEN, at_base=CLEAN)
        self.assertEqual(fails, BROKEN)
        self.assertIn('this ticket broke it', note)

    def test_already_broken_at_base_blocks_NOTHING(self):
        """THE RULE. Without it, one red base branch fails every ticket forever and the gate
        gets turned off — which is how a gate stops existing."""
        fails, note, _ = self._run(now=BROKEN, at_base=BROKEN)
        self.assertEqual(fails, [], 'a pre-existing breakage was blamed on this ticket')
        self.assertIn('pre-existing', note)

    def test_no_baseline_sha_blames_the_ticket_and_says_so(self):
        """Fail CLOSED when the question cannot be asked — but never silently."""
        fails, note, calls = self._run(now=BROKEN, at_base=CLEAN, base_sha='')
        self.assertEqual(fails, BROKEN)
        self.assertIn('no baseline sha', note)
        self.assertEqual(calls, ['/work'], 'it tried to build a baseline with no sha')

    def test_an_unavailable_baseline_worktree_blames_the_ticket_and_says_so(self):
        fails, note, _ = self._run(now=BROKEN, at_base=CLEAN, worktree_ok=False)
        self.assertEqual(fails, BROKEN)
        self.assertIn('baseline worktree unavailable', note)

    def test_the_baseline_builds_ELSEWHERE_never_the_tickets_worktree(self):
        """An agent's work must never be at risk from a check about that work."""
        _, _, calls = self._run(now=BROKEN, at_base=BROKEN)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], '/work')
        self.assertNotEqual(calls[1], '/work', "the baseline built in the ticket's own worktree")

    def test_a_gate_error_never_kills_the_run(self):
        with (
            patch.object(m, '_build_gate', side_effect=[(BROKEN, 'failed'), RuntimeError('boom')]),
            patch.object(m, '_git', return_value=type('R', (), {'returncode': 0, 'stdout': ''})()),
        ):
            fails, note = m._build_gate_baselined('/work', 'a' * 40)
        self.assertEqual(fails, BROKEN)
        self.assertIn('baseline errored', note)

    def test_a_SKIPPED_baseline_never_blames_the_ticket(self):
        """THE SECOND WRONG ANSWER. Every skip branch of the gate returns an EMPTY fails
        list, so branching only on `if base_fails` read a skip as a clean build and blamed
        the ticket. Reachable in practice: the throwaway baseline has no node_modules, so it
        skips with 'deps unavailable' exactly when the ticket's own tree builds and fails
        for a pre-existing reason. Blaming someone on a question that was never answered is
        the worst of the three outcomes."""
        for note in (
            'skipped(deps unavailable (clone not warmed))',
            'skipped(no build script)',
            'skipped(build timed out)',
            'skipped(gate error: boom)',
        ):
            with self.subTest(note=note):
                fails, verdict, _ = self._run(now=BROKEN, at_base=SKIPPED, base_note=note)
                self.assertEqual(fails, [], f'a {note} baseline was read as a clean build')
                self.assertIn('unanswerable', verdict)

    def test_the_baseline_is_given_the_run_s_env_files(self):
        """THE FIRST WRONG ANSWER, in the other direction. A detached worktree has no `.env`,
        so any build that reads env at build time (Vite `VITE_*`, Next `NEXT_PUBLIC_*` — the
        Firebase case this gate exists for) failed at base for a reason unrelated to the base
        commit, `base_fails` was always truthy, and the gate excused EVERY regression while
        logging that it ran."""
        import os
        import tempfile

        work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        with open(os.path.join(work, '.env'), 'w') as f:
            f.write('VITE_KEY=abc\n')

        seen = {}

        def fake_gate(cwd):
            if cwd != work:
                seen['baseline_has_env'] = os.path.exists(os.path.join(cwd, '.env'))
                return CLEAN, 'passed'
            return BROKEN, 'failed'

        with (
            patch.object(m, '_build_gate', side_effect=fake_gate),
            patch.object(
                m,
                '_git',
                side_effect=lambda argv, **kw: type(
                    'R', (), {'returncode': 1 if 'ls-files' in argv else 0, 'stdout': ''}
                )(),
            ),
            patch.object(m, '_MATERIALISED_ENV_FILES', {'.env'}),
        ):
            m._build_gate_baselined(work, 'a' * 40)

        self.assertTrue(
            seen.get('baseline_has_env'),
            'the baseline built without the env the ticket had — it fails for a '
            'reason unrelated to the base commit, and the gate then excuses '
            'every real regression',
        )

    def test_a_TRACKED_env_at_base_is_NOT_overwritten__real_git(self):
        """A REAL REPO, because the stub made this guard a no-op by construction.

        Every other fixture in this file patches `_git` so `ls-files` returns 1 — nothing is
        ever tracked — so `and not _path_is_tracked(tmp, name)` could be deleted outright and
        the suite stayed identical for THREE consecutive rounds. Making the stub argv-aware
        fixed the previous dishonesty without ever exercising the tracked branch.

        So this builds a real git repo whose committed tree contains its own `.env`, and
        asserts the ambient copy does not clobber it: the baseline must build what the BASE
        COMMIT says, which is the entire premise of comparing like with like.
        (PR #451 review 6)"""
        import os
        import subprocess
        import tempfile

        def git(cwd, *a):
            return subprocess.run(['git', '-C', cwd, *a], capture_output=True, text=True)

        work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        git(work, 'init', '-q')
        git(work, 'config', 'user.email', 't@t.t')
        git(work, 'config', 'user.name', 't')
        with open(os.path.join(work, '.env'), 'w') as f:
            f.write('FROM_THE_BRANCH=1\n')  # TRACKED — this is branch content
        git(work, 'add', '-A')
        git(work, 'commit', '-q', '-m', 'base')
        base_sha = git(work, 'rev-parse', 'HEAD').stdout.strip()
        # the run's ambient copy, which must NOT win over committed content
        with open(os.path.join(work, '.env'), 'w') as f:
            f.write('FROM_THE_RUN=1\n')

        seen = {}

        # an UNTRACKED ambient file too, so the copy path itself is exercised — the tracked
        # one above proves the guard, this one proves the mode. Reverting the baseline
        # copy's chmod was green before this. (PR #451 review 7)
        with open(os.path.join(work, '.env.local'), 'w') as f:
            f.write('AMBIENT=1\n')
        os.chmod(os.path.join(work, '.env.local'), 0o644)

        def fake_gate(cwd):
            if cwd != work:
                with open(os.path.join(cwd, '.env')) as f:
                    seen['baseline_env'] = f.read()
                seen['ambient_mode'] = os.stat(os.path.join(cwd, '.env.local')).st_mode & 0o777
                return CLEAN, 'passed'
            return BROKEN, 'failed'

        with (
            patch.object(m, '_build_gate', side_effect=fake_gate),
            patch.object(m, '_MATERIALISED_ENV_FILES', {'.env', '.env.local'}),
        ):
            m._build_gate_baselined(work, base_sha)

        self.assertEqual(
            seen.get('baseline_env'),
            'FROM_THE_BRANCH=1\n',
            "the run's ambient .env overwrote a TRACKED .env in the baseline worktree — the "
            'baseline then builds something the base commit does not say',
        )
        self.assertEqual(
            seen.get('ambient_mode'),
            0o600,
            'the env copied into the baseline worktree is world-readable '
            '— same secrets as every other write path, same mode',
        )


class TheGateIsACTUALLYWIREDTest(unittest.TestCase):
    """The blame rule is half the fix; the WIRING is the other half.

    Reported on PR #451 review 2: every test above drives `_build_gate_baselined` directly
    with the gate stubbed, so deleting both call sites — or flipping `BUILD_GATE_ALL` to
    '0' — left all of them green while the pipeline went back to building code and never
    running it. Per this repo's R1, the thing under test was the thing stubbed out.

    THIS CLASS USED TO READ SOURCE, AND NO LONGER HAS TO. It walked `_implement_batch`'s
    AST counting reachable calls to `_build_gate_baselined`, for a stated reason: "driving
    a real `_implement_batch` needs a claim, a worker and a repo". The call sites live
    inside `run_chain`, which was a 658-line closure nested in that function and therefore
    uncallable. It was lifted to module level (`runner/chain.py`), so the wiring is now
    checked by RUNNING it, in `runner/tests/test_chain.py`:

        test_an_ordinary_ticket_is_actually_built     the gate runs for a normal ticket
        test_the_gate_runs_again_after_a_fix_attempt  and again after each fix attempt
        test_the_fast_lane_does_not_double_build      the fast lane still bypasses it
        test_the_killswitch_still_switches_it_off     BUILD_GATE_ALL=0 stops it dead

    Those are strictly stronger than the AST count they replace: an AST walk cannot tell a
    reachable call from one standing behind a condition that is false in production, which
    is the exact mutation the deleted `test_the_guard_is_ACTUALLY_TRUE_for_an_ordinary_ticket`
    was written to catch by EVALUATING the guard against a fixture. Running the pipeline
    evaluates it against the real module state instead of a dict of bindings.

    What stays here is the pair a behavioural test genuinely cannot cover: the shipped
    DEFAULT of the flag, and the whitelist of names the guard is allowed to consult.
    """

    def test_the_default_is_ON(self):
        self.assertEqual(
            m.BUILD_GATE_ALL, '1', 'the build gate ships OFF — an ordinary ticket is never built'
        )

    def _guard_tests(self):
        """The `if` TEST expression of every guard that wraps a gate call (AST nodes)."""
        import ast
        import inspect
        import textwrap

        tree = ast.parse(textwrap.dedent(inspect.getsource(m.run_chain)))
        tests = []
        for node in ast.walk(tree):
            if isinstance(node, ast.If) and '_build_gate_baselined' in ast.dump(
                ast.Module(body=node.body, type_ignores=[])
            ):
                tests.append(node.test)
        return tests

    def test_the_guard_CONSULTS_NOTHING_ELSE(self):
        """`test_chain.py` pins behaviour under the module state it sets up; this pins the
        NAMES. A guard that consults a fourth thing — an env read, a claim field, a new
        module flag — may be true in that harness and false in production, which is the
        same silent-off failure with an extra step. Whitelisted deliberately: when the
        guard legitimately grows a condition, this line is the place that says so out loud.

        `main` is on the list because the flag is reached as `main.BUILD_GATE_ALL` from the
        sibling module — that IS the flag, not a fourth thing.

        The list held `fast_lane` too until the preview feature was removed, when the guard
        stopped asking whether this ticket had skipped its LLM reviews. It is now down to
        the kill-switch alone, which is stricter, not looser.
        """
        import ast

        tests = self._guard_tests()
        self.assertTrue(tests, 'no `if` guards a call to the gate at all')
        allowed = {'main'}
        for t in tests:
            names = {n.id for n in ast.walk(t) if isinstance(n, ast.Name)}
            self.assertEqual(
                names,
                allowed,
                f'the guard `{ast.unparse(t)}` consults {sorted(names - allowed)} '
                'as well — pin the new condition here on purpose, or the gate '
                'can be switched off by something no test evaluates',
            )
            self.assertFalse(
                [n for n in ast.walk(t) if isinstance(n, ast.Call)],
                f'the guard `{ast.unparse(t)}` calls something — its value is '
                'no longer decidable from the flag and the lane alone',
            )


if __name__ == '__main__':  # pragma: no cover
    unittest.main()
