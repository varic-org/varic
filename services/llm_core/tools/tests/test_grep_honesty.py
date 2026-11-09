"""FB-33 (R135): a bounded search may not report an unbounded negative.

A tester asked chat to rename a UI string in their own repo. Chat answered "I can't locate
the exact string … anywhere in the codebase (.tsx, .ts, or otherwise)" and then, a turn
later, fabricated the contents of a file it had never read. The string was two greps away.
Nothing in the failure was the model's imagination: the tool it called returned, verbatim,

    [no matches] Pattern '…' not found in the codebase.

after a 2-second, single-extension, whole-repo walk that could not be scoped to a
subdirectory. Three different outcomes — finished-and-empty, timed-out, capped — were
indistinguishable to the model, and the prompt never explained any of them.

THIS module holds the outcome messages themselves: every result names its own scope
(pattern, filter, path, files, elapsed) and none of them claims anything about "the
codebase" — on a hit, on a miss, on a cap, and on a file that could not be read at all.

The rest of the suite sits in flat siblings: where the walk may go in
`test_grep_honesty_scope.py`, its bounds in `_budget`, the extension filter and the
local↔cloud tool definitions in `_parity`, the other sandbox consumers in `_backend`, what
reaches the model in `_prompt`, and the ripgrep engine in `_rg`. There is ONE copy of the
tools (`llm_core.tools`): cloud chat runs it on the project's box, so the cloud plane has no
second copy to compare. The fixtures and the engine pin they share are
in `grep_harness.py`.

PLATFORM CAVEAT (applies to every module in the set). These suites run on one platform at a
time, and the cloud plane runs on Linux while most development is on macOS. Case sensitivity
is the trap: `path='SRC'` resolves on macOS's case-insensitive filesystem and does not on the
cloud box, so no assertion may depend on a case-folded path either succeeding or failing.
Containment assertions are safe (they turn on realpath prefixes, not case); recall assertions
use the exact on-disk spelling for that reason.

Run:
    PYTHONPATH=services python -m unittest llm_core.tools.tests.test_grep_honesty -v
"""

import os
import re
import tempfile
import unittest
from pathlib import Path

from llm_core import tools as orch_tools
from llm_core.tools import grep_code, read_file
from llm_core.tools.tests.grep_harness import (
    _ELAPSED_RE,
    _NEEDLE,
    SERVICES,
    _write,
    set_up_module,
    tear_down_module,
)

setUpModule = set_up_module
tearDownModule = tear_down_module


class _FireOnDemand:
    """A threading.Timer stand-in whose deadline is tripped by hand.

    A real timeout is a race — the test would have to build a repo slow enough to
    outlast the budget and hope. This makes the timed-out branch deterministic.

    `latest` is a class attribute and therefore SHARED: an earlier grep_code that
    returned before the trigger ran would leave a stale instance behind, and the next
    test would happily "fire" a dead timer and assert against a result that was never
    interrupted. So every run resets it, and `assert_fired` makes a helper that never
    tripped a failure rather than a silent pass.
    """

    latest = None

    def __init__(self, interval, function):
        self.function = function
        self.fired = False
        _FireOnDemand.latest = self

    @classmethod
    def reset(cls):
        cls.latest = None

    @classmethod
    def assert_fired(cls, testcase):
        testcase.assertIsNotNone(cls.latest, 'grep_code never constructed its timer')
        testcase.assertTrue(
            cls.latest.fired,
            'the deadline never tripped — this result is not a timeout, '
            'and asserting on it would prove nothing',
        )

    def start(self):
        pass

    def cancel(self):
        pass

    def fire(self):
        self.fired = True
        self.function()


class GrepOutcomeMessageTestCase(unittest.TestCase):
    """Each of the three outcomes must be distinguishable AND honest about its scope."""

    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.root = Path(self.base) / 'repo'
        _write(self.root / 'src' / 'app.tsx', f'const label = "{_NEEDLE}"\n')

    # ── [no matches] ─────────────────────────────────────────────────────────
    def _empty(self, **kw):
        return grep_code('a-string-that-is-really-not-here', project_root=str(self.root), **kw)

    def test_zero_hits_never_claims_the_codebase(self):
        out = self._empty()
        self.assertTrue(out.startswith('[no matches]'), out)
        # The exact sentence FB-33 was reported on.
        self.assertNotIn('not found in the codebase', out)
        self.assertNotIn('anywhere', out)

    def test_zero_hits_states_the_scope_it_actually_searched(self):
        out = self._empty()
        self.assertIn('the whole project', out)
        self.assertIn('file(s)', out)  # files scanned
        self.assertRegex(out, _ELAPSED_RE)  # elapsed
        self.assertIn('scanned 1 file(s)', out)  # the real count

    def test_zero_hits_names_the_extension_filter_that_narrowed_it(self):
        out = self._empty(extension='py')
        self.assertIn('.py', out)
        self.assertIn('all text files', self._empty())

    def test_zero_hits_tells_the_model_to_widen_before_concluding(self):
        out = self._empty()
        self.assertIn('widen', out.lower())
        self.assertIn('FOR WHAT WAS SEARCHED', out)

    # ── [truncated] ──────────────────────────────────────────────────────────
    def test_truncated_announces_the_cap_and_the_scope(self):
        _write(self.root / 'many.txt', 'hit\n' * 200)
        out = grep_code('hit', project_root=str(self.root))
        self.assertIn('[truncated]', out)
        self.assertIn(f'first {orch_tools._GREP_MAX_RESULTS} matches', out)
        self.assertIn('file(s)', out)
        self.assertIn('More matches may exist', out)

    # ── [timeout] ────────────────────────────────────────────────────────────
    def _timed_out(self, pattern, before_walk=True):
        """Run grep_code with the deadline tripped by hand.

        `before_walk` trips it as the timer "starts" (nothing is ever scanned);
        otherwise it trips once one file has been searched, which is the partial
        result — the outcome that used to look exactly like a complete one.
        """
        _FireOnDemand.reset()
        real_timer = orch_tools.threading.Timer
        real_gate = orch_tools.should_show_in_tree
        # Fire on the 1st candidate file (nothing scanned yet) or the 2nd (one file
        # fully searched, so the result carries real matches AND the incomplete marker).
        fire_on = 1 if before_walk else 2
        seen = []

        def _gate(name):
            ok = real_gate(name)
            if ok:
                seen.append(name)
                if len(seen) >= fire_on:
                    _FireOnDemand.latest.fire()
            return ok

        orch_tools.threading.Timer = _FireOnDemand
        orch_tools.should_show_in_tree = _gate
        try:
            out = grep_code(pattern, project_root=str(self.root))
        finally:
            orch_tools.threading.Timer = real_timer
            orch_tools.should_show_in_tree = real_gate
        _FireOnDemand.assert_fired(self)
        return out

    def test_timeout_with_no_hits_says_incomplete_not_absent(self):
        out = self._timed_out('no-such-string')
        self.assertTrue(out.startswith('[timeout]'), out)
        self.assertIn('INCOMPLETE', out)
        self.assertIn('may well exist', out)
        self.assertIn("do NOT report this as 'not found'", out)
        self.assertNotIn('[no matches]', out)
        self.assertNotIn('not found in the codebase', out)

    def test_timeout_reports_how_much_it_got_through(self):
        out = self._timed_out('no-such-string')
        self.assertIn('file(s)', out)
        self.assertIn('stopped by its', out)
        self.assertRegex(out, _ELAPSED_RE)

    def test_a_partial_result_is_labelled_partial(self):
        _write(self.root / 'src' / 'b.tsx', f'const other = "{_NEEDLE}"\n')
        _write(self.root / 'src' / 'c.tsx', f'const third = "{_NEEDLE}"\n')
        out = self._timed_out(_NEEDLE, before_walk=False)
        self.assertIn('.tsx:1:', out)  # at least one real match
        self.assertIn('[timeout]', out)  # ...and it says so anyway
        self.assertIn('partial', out)
        self.assertIn('never reached', out)

    def test_the_three_outcomes_are_distinguishable_from_each_other(self):
        markers = {
            self._empty().split(']')[0] + ']',
            self._timed_out('no-such-string').split(']')[0] + ']',
        }
        _write(self.root / 'many.txt', 'hit\n' * 200)
        capped = grep_code('hit', project_root=str(self.root))
        markers.add(capped.splitlines()[-1].split(']')[0] + ']')
        self.assertEqual(markers, {'[no matches]', '[timeout]', '[truncated]'})


class SuccessfulSearchDisclosureTestCase(unittest.TestCase):
    """A search that finds something is STILL a bounded search.

    `facts` was computed and then dropped on every path where `results` was non-empty,
    so a result that skipped two symlinks, failed to read a directory and clipped a
    2 MiB file was indistinguishable from a clean total search. That is FB-33's own
    failure mode — a partial answer presented as a complete one — sitting inside the fix
    for FB-33, found on the second round of review after `.d.ts` was the first.
    """

    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.root = Path(self.base) / 'repo'
        _write(self.root / 'small.txt', f'{_NEEDLE}\n')
        _write(Path(self.base) / 'outside' / 'secret.txt', 'nothing\n')

    def test_a_plain_successful_search_still_states_its_scope(self):
        out = grep_code(_NEEDLE, project_root=str(self.root))
        self.assertIn('small.txt:1:', out)
        self.assertTrue(out.splitlines()[-1].startswith('[scope]'), out)
        self.assertIn('scanned 1 file(s)', out)

    def test_a_clipped_file_is_disclosed_even_when_the_search_matched(self):
        big = self.root / 'big.js'
        big.write_text(
            'x' * (orch_tools._GREP_MAX_FILE_BYTES + 64) + f'\n{_NEEDLE}\n', encoding='utf-8'
        )
        out = grep_code(_NEEDLE, project_root=str(self.root))
        self.assertIn('small.txt:1:', out)  # it DID find something
        self.assertIn('were searched only to the first', out)  # ...and says what it missed

    def test_a_skipped_symlink_is_disclosed_even_when_the_search_matched(self):
        os.symlink(str(Path(self.base) / 'outside' / 'secret.txt'), str(self.root / 'notes.txt'))
        out = grep_code(_NEEDLE, project_root=str(self.root))
        self.assertIn('small.txt:1:', out)
        self.assertIn('symlink(s) pointing outside the project were skipped', out)

    def test_an_unreadable_directory_is_disclosed_even_when_the_search_matched(self):
        locked = self.root / 'locked'
        _write(locked / 'x.txt', 'nothing\n')
        os.chmod(str(locked), 0o000)
        try:
            out = grep_code(_NEEDLE, project_root=str(self.root))
        finally:
            os.chmod(str(locked), 0o755)
        self.assertIn('small.txt:1:', out)
        self.assertIn('could not be read and were skipped', out)

    def test_the_disclosure_line_is_not_mistaken_for_a_match(self):
        from llm_core import agent_sdk

        out = grep_code(_NEEDLE, project_root=str(self.root))
        self.assertEqual(agent_sdk._outcome_marker(out), 'ok')

    def test_the_clip_boundary_is_bytes_not_characters(self):
        """Text-mode `read(N)` counts CHARACTERS while `size` is BYTES, so a multibyte
        file well under the cap could be read in full and still disclosed as clipped. A
        disclosure that cries wolf teaches the model to discount the ones that matter.
        The read is binary now, so both halves of the boundary are bytes."""
        cap = orch_tools._GREP_MAX_FILE_BYTES
        # 3 bytes per char in UTF-8: comfortably under the cap in bytes, and far under
        # it in characters — the old code called this clipped.
        under = self.root / 'cjk_small.txt'
        under.write_text('観' * ((cap // 3) - 5000) + f'\n{_NEEDLE}\n', encoding='utf-8')
        self.assertLess(under.stat().st_size, cap)
        out = grep_code(_NEEDLE, project_root=str(self.root))
        self.assertIn('cjk_small.txt', out)  # the tail WAS reached
        self.assertNotIn('were searched only to the first', out)  # ...and no false clip
        under.unlink()

        # Over the cap in bytes: genuinely clipped, and said so.
        over = self.root / 'cjk_big.txt'
        over.write_text('観' * ((cap // 3) + 50_000), encoding='utf-8')
        self.assertGreater(over.stat().st_size, cap)
        self.assertIn(
            'were searched only to the first',
            grep_code('no-match-at-all', project_root=str(self.root)),
        )


class UnreadableDisclosureTestCase(unittest.TestCase):
    """F8: a directory or file we could not read is a KNOWN GAP in the claimed coverage."""

    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.root = Path(self.base) / 'repo'
        _write(self.root / 'src' / 'ok.txt', 'ordinary\n')
        self.locked = self.root / 'locked'
        _write(self.locked / 'hidden.txt', 'ordinary\n')

    def tearDown(self):
        os.chmod(str(self.locked), 0o755)

    def test_an_unreadable_directory_is_counted_and_named(self):
        os.chmod(str(self.locked), 0o000)
        out = grep_code('no-match-at-all', project_root=str(self.root))
        self.assertIn('could not be read and were skipped', out)

    def test_a_clean_search_says_nothing_about_skips(self):
        out = grep_code('no-match-at-all', project_root=str(self.root))
        self.assertNotIn('could not be read', out)


class CapMessageTestCase(unittest.TestCase):
    def test_the_cap_message_demands_the_disclosure(self):
        source = SERVICES / 'backend' / 'devtools' / 'chat_vendor_rounds.py'
        text = ' '.join(re.sub(r"'\s*\n\s*'", '', source.read_text()).split())
        self.assertIn('ran out of searches', text)
        self.assertIn('Do NOT report anything as absent', text)


class ReadFileHonestyTestCase(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.root = Path(self.base) / 'repo'
        _write(self.root / 'src' / 'app.tsx', 'ok\n')

    def test_a_missing_path_is_about_the_path_not_the_repository(self):
        out = read_file('src/Nope.tsx', project_root=str(self.root))
        self.assertTrue(out.startswith('[error]'), out)
        self.assertIn('resolved relative to the project root', out)
        self.assertIn('grep_code', out)
        self.assertIn('says nothing about whether the file exists elsewhere', out)

    def test_a_too_long_path_component_is_an_error_not_an_exception(self):
        """`OSError: [Errno 63] File name too long` comes out of stat() itself, not as a
        False answer. edit_file and grep_code both guarded this errno; read_file did not,
        and `path` is model-supplied — so on the cloud plane one long component killed
        the user's whole turn."""
        for n in (256, 5000):
            for label, fn in (('orchestrator', read_file),):
                with self.subTest(chars=n, plane=label):
                    out = fn('x' * n, project_root=str(self.root))
                    self.assertIsInstance(out, str)
                    self.assertTrue(out.startswith('[error]'), out[:120])

    def test_read_file_never_raises_on_any_hostile_path(self):
        for value in ('a\x00b', '../' * 200, 'y' * 300 + '/z', '\n\n', ''):
            for label, fn in (('orchestrator', read_file),):
                with self.subTest(path=repr(value)[:24], plane=label):
                    self.assertIsInstance(fn(value, project_root=str(self.root)), str)

    def test_a_directory_is_named_as_a_directory(self):
        out = read_file('src', project_root=str(self.root))
        self.assertIn('not a file', out)


if __name__ == '__main__':
    unittest.main()
