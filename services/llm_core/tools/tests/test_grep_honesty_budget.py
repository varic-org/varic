"""THE BOUNDS — the time budget, and the promise that a search never wedges the turn.

The budget is what made the FB-33 message a lie: the walk stopped early and said nothing had
been found. These pin the budget's own arithmetic and its ceiling, and that a blocking
operation cannot hold the event loop while it runs.

Run:
    PYTHONPATH=services python -m unittest llm_core.tools.tests.test_grep_honesty_budget -v
"""

import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from llm_core import tools as orch_tools
from llm_core.tools import grep_code
from llm_core.tools.tests.grep_harness import (
    SERVICES,
    _write,
    set_up_module,
    tear_down_module,
)

setUpModule = set_up_module
tearDownModule = tear_down_module


class GrepBudgetTestCase(unittest.TestCase):
    """The knob, exercised through the ENV — not by reading the constant it sets.

    The first version of this asserted `_GREP_TIMEOUT_SECONDS <= 120` with nothing
    exported, which passed against the old 2-second code too. A bound that is not
    driven is not tested.
    """

    CEILING = 120

    def _with_env(self, value):
        os.environ['VARIC_GREP_TIMEOUT_S'] = value
        try:
            return orch_tools._env_seconds('VARIC_GREP_TIMEOUT_S', 10, 1, self.CEILING)
        finally:
            os.environ.pop('VARIC_GREP_TIMEOUT_S', None)

    def test_the_budget_is_overridable(self):
        self.assertEqual(self._with_env('30'), 30)

    def test_garbage_falls_back_and_a_sub_floor_value_clamps_up(self):
        for value, expected in (
            ('0', 1),
            ('-5', 1),
            ('nonsense', 10),
            ('', 10),
            ('3.5', 10),
            ('  ', 10),
        ):
            with self.subTest(env=value):
                self.assertEqual(self._with_env(value), expected)

    def test_an_absurd_budget_is_clamped_not_honoured(self):
        # A knob with no ceiling is a hang with extra steps — and int() eats both of
        # these, so neither is rejected as garbage on the way in.
        for value in ('999999999', '10_000', str(self.CEILING + 1)):
            with self.subTest(env=value):
                self.assertEqual(self._with_env(value), self.CEILING)

    def test_the_clamp_is_what_the_module_actually_uses(self):
        # Drives the real constant through the real env, in a subprocess so the import
        # happens with the variable set — the only way to prove the wiring, not just
        # the helper.
        import subprocess

        out = subprocess.run(
            [
                sys.executable,
                '-c',
                'from llm_core.tools import _GREP_TIMEOUT_SECONDS as b; print(b)',
            ],
            capture_output=True,
            text=True,
            env={**os.environ, 'PYTHONPATH': str(SERVICES), 'VARIC_GREP_TIMEOUT_S': '999999999'},
        )
        self.assertEqual(out.stdout.strip(), str(self.CEILING), out.stderr)

    def test_the_default_budget_is_at_least_ten_seconds(self):
        self.assertGreaterEqual(orch_tools._GREP_TIMEOUT_SECONDS, 10)


class BlockingOperationTestCase(unittest.TestCase):
    """F2: the deadline is polled BETWEEN operations, so a single blocking one escapes it."""

    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.root = Path(self.base) / 'repo'
        _write(self.root / 'src' / 'ok.txt', 'ordinary\n')

    def test_a_fifo_is_skipped_rather_than_opened(self):
        """open() on a FIFO with no writer blocks FOREVER, and no timer inside grep_code
        can rescue a thread parked in a syscall. Non-regular files are gated out before
        anything opens them.

        BOUNDED ON PURPOSE. The unbounded version of this test is the bug it is testing
        for: preflight runs this module, and a hung gate produces no output and no
        verdict — this repo already lost a deploy to exactly that (docs/TODO.md, the
        08-11 SSE hang). A daemon thread plus a join timeout means the failure mode is a
        red test, not a wedged pipeline.
        """
        os.mkfifo(str(self.root / 'src' / 'pipe'))
        box = {}

        def _run():
            box['out'] = grep_code('ordinary', project_root=str(self.root))

        worker = threading.Thread(target=_run, daemon=True)
        worker.start()
        worker.join(timeout=20)
        self.assertFalse(
            worker.is_alive(), 'grep_code blocked on a FIFO — it opened a non-regular file'
        )
        self.assertIn('src/ok.txt', box['out'])

    def test_a_huge_file_is_clipped_and_the_clip_is_disclosed(self):
        big = self.root / 'src' / 'bundle.js'
        big.write_text('x' * (orch_tools._GREP_MAX_FILE_BYTES + 4096), encoding='utf-8')
        out = grep_code('no-match-anywhere', project_root=str(self.root))
        self.assertIn('were searched only to the first', out)

    def test_a_match_past_the_byte_cap_is_not_reported_as_absence(self):
        big = self.root / 'src' / 'bundle.js'
        big.write_text(
            'x' * (orch_tools._GREP_MAX_FILE_BYTES + 16) + '\nNEEDLE_PAST_CAP\n', encoding='utf-8'
        )
        out = grep_code('NEEDLE_PAST_CAP', project_root=str(self.root))
        # It genuinely did not see it — and it says which files it only partly read,
        # which is the difference between a bounded answer and a false one.
        self.assertIn('[no matches]', out)
        self.assertIn('were searched only to the first', out)

    def test_an_overrunning_search_is_never_labelled_complete(self):
        """Catastrophic backtracking: `(a+)+$` against 29 a's-then-a-b measured 22.6s
        against a 10s budget, and the first version of this fix reported "Search
        completed … in 22.6s" — the most confident lie the tool could tell. The deadline
        cannot help: `stop_event` is polled between operations, and this is one
        operation.

        The CLOCK is faked rather than the regex re-run. Re-deriving a known property of
        Python's regex engine costs the gate ~3s of real backtracking on every run and
        proves nothing this assertion does not; what must not regress is the LABELLING.
        """
        _write(self.root / 'src' / 'slow.txt', 'ordinary\n')

        class _Clock:
            ticks = iter((0.0, 99.0))

            @staticmethod
            def monotonic():
                return next(_Clock.ticks)

        real_time = orch_tools.time
        orch_tools.time = _Clock
        try:
            out = grep_code('no-match-at-all', project_root=str(self.root))
        finally:
            orch_tools.time = real_time
        self.assertTrue(out.startswith('[timeout]'), out)
        self.assertIn('overran its', out)
        self.assertIn('inside a single operation', out)
        self.assertNotIn('[no matches]', out)
        # ...and it must not call itself complete in the same breath. One string read
        # "[timeout] INCOMPLETE — … the complete set of all text files under the whole
        # project", which is a contradiction the reader has to resolve.
        self.assertNotIn('the complete set', out)

    def test_nothing_raises_no_matter_how_bad_the_argument(self):
        # Every refusal is a STRING. On the cloud plane an exception escaping grep_code
        # is a 500 for the user's whole chat turn — the docstring promises this and F3
        # proved `path='a\x00b'` broke the promise.
        bad = ('a\x00b', 'x' * 5000, '../' * 200, '\n\n', '~/../../etc', 0, [], {'a': 1})
        for label, fn in (('orchestrator', grep_code),):
            for value in bad:
                with self.subTest(plane=label, path=repr(value)[:24]):
                    out = fn('x', project_root=str(self.root), path=value)
                    self.assertIsInstance(out, str)
            for value in (None, 0, [], {'a': 1}, 3.5):
                with self.subTest(plane=label, extension=repr(value)[:24]):
                    self.assertIsInstance(
                        fn('ordinary', project_root=str(self.root), extension=value), str
                    )


if __name__ == '__main__':
    unittest.main()
