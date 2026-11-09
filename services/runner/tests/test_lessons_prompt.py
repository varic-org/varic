"""Recall reaches the model through the PROMPT and through nothing else.

Split out of `test_lessons.py` (667 lines, over the ceiling). Invariant 3 (the worker and
the two review builders include the lessons block IFF lessons are non-empty) and
invariant 2, which is the reason the feature is safe to ship: nothing is written to disk,
so no lesson path needs a `.git/info/exclude` pattern and worktree-commit isolation stays
intact because there is nothing to exclude.

`TestPromptOnlyNoDiskLeak` lives HERE, with the injection tests, because prompt-only IS
the claim those tests make concrete — it patches `builtins.open` to explode on any write
mode and drives `_distill_lessons` / `_fetch_lessons` through it. Every name it touches is
bound at module import, so nothing loads a file inside the patched window.

Run:
    cd services && python3 -m unittest runner.tests.test_lessons_prompt
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from runner.lessons_harness import BASE, HEADERS, _proc, _review_kwargs
from runner.main import (
    _RUNNER_INJECTED_PATTERNS,
    _architect_review,
    _bughunter_review,
    _distill_lessons,
    _fetch_lessons,
    _worker_prompt,
)


# ───────────────────────────── prompt-builder injection ──────────────────────
class TestWorkerPromptInjection(unittest.TestCase):
    TICKET = {'id': 'T1', 'agent': 'bughunter', 'raw_markdown': 'do the thing'}

    def test_block_present_when_lessons_given(self):
        p = _worker_prompt(self.TICKET, 'ctx', lessons='- [avoid] do not foo')
        self.assertIn('RELEVANT PAST LESSONS', p)
        self.assertIn('do not foo', p)

    def test_block_absent_when_no_lessons(self):
        p = _worker_prompt(self.TICKET, 'ctx', lessons='')
        self.assertNotIn('RELEVANT PAST LESSONS', p)

    def test_block_absent_by_default(self):
        # default lessons='' — back-compat for callers that don't pass lessons.
        p = _worker_prompt(self.TICKET, 'ctx')
        self.assertNotIn('RELEVANT PAST LESSONS', p)


class TestReviewPromptInjection(unittest.TestCase):
    """The review builders construct a prompt, then Popen the claude subprocess. We mock
    the git-diff (subprocess.run) and the claude (subprocess.Popen) so we exercise the
    string-building path and assert on the prompt actually sent to Popen."""

    def setUp(self):
        # Prompt-building is the subject, not credentials — opt into ambient auth
        # (see TestDistillLessons.setUp for the rationale).
        os.environ['VARIC_ALLOW_AMBIENT_AUTH'] = '1'
        self.addCleanup(os.environ.pop, 'VARIC_ALLOW_AMBIENT_AUTH', None)

    def _run_review(self, fn, lessons):
        diff = mock.MagicMock(stdout='diff --git a/x b/x\n+changed\n')
        # Popen → an empty assistant stream so the builder returns [] cleanly.
        popen = mock.MagicMock()
        popen.stdout.readline.side_effect = ['']
        popen.wait.return_value = 0
        with (
            mock.patch('runner.main.subprocess.run', return_value=diff),
            mock.patch('runner.main.subprocess.Popen', return_value=popen) as m_popen,
        ):
            fn(**_review_kwargs(lessons))
        # The prompt is argv[0]'s -p value; grab the full command and find it.
        cmd = m_popen.call_args[0][0]
        return cmd[cmd.index('-p') + 1]

    def test_bughunter_includes_block_when_lessons(self):
        prompt = self._run_review(_bughunter_review, '- [avoid] races in queue')
        self.assertIn('KNOWN RECURRING ISSUES', prompt)
        self.assertIn('races in queue', prompt)

    def test_bughunter_omits_block_when_no_lessons(self):
        prompt = self._run_review(_bughunter_review, '')
        self.assertNotIn('KNOWN RECURRING ISSUES', prompt)

    def test_architect_includes_block_when_lessons(self):
        prompt = self._run_review(_architect_review, '- [avoid] god object')
        self.assertIn('KNOWN RECURRING ISSUES', prompt)
        self.assertIn('god object', prompt)

    def test_architect_omits_block_when_no_lessons(self):
        prompt = self._run_review(_architect_review, '')
        self.assertNotIn('KNOWN RECURRING ISSUES', prompt)


# ───────────────────── prompt-only / no-disk-leak invariant ──────────────────
class TestPromptOnlyNoDiskLeak(unittest.TestCase):
    def test_no_lesson_path_in_injected_patterns(self):
        # ReasoningBank writes NOTHING to the worktree, so — unlike the rulebook —
        # no lesson path needs a .git/info/exclude pattern. Assert none leaked in.
        joined = ' '.join(_RUNNER_INJECTED_PATTERNS).lower()
        self.assertNotIn('lesson', joined)

    def test_distill_does_not_write_to_disk(self):
        # _distill_lessons must not open() any file for writing. Patch builtins.open to
        # explode on write modes and confirm the function still completes.
        real_open = open

        def guard(path, mode='r', *a, **k):
            if any(m in mode for m in ('w', 'a', 'x', '+')):
                raise AssertionError(f'distill wrote to disk: {path} ({mode})')
            return real_open(path, mode, *a, **k)

        with (
            mock.patch('runner.main.subprocess.run', return_value=_proc('[]')),
            mock.patch('builtins.open', side_effect=guard),
        ):
            out = _distill_lessons({'id': 'T1'}, 'done', [], '', [], '', 'm')
        self.assertEqual(out, [])

    def test_fetch_does_not_write_to_disk(self):
        real_open = open

        def guard(path, mode='r', *a, **k):
            if any(m in mode for m in ('w', 'a', 'x', '+')):
                raise AssertionError(f'fetch wrote to disk: {path} ({mode})')
            return real_open(path, mode, *a, **k)

        resp = mock.MagicMock(status_code=200)
        resp.json.return_value = {'rendered': '- x', 'ids': [1]}
        with (
            mock.patch('runner.main.requests.get', return_value=resp),
            mock.patch('builtins.open', side_effect=guard),
        ):
            rendered, ids = _fetch_lessons(BASE, HEADERS)
        self.assertEqual((rendered, ids), ('- x', [1]))


if __name__ == '__main__':
    unittest.main()
