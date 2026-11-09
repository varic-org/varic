"""Tests for refactor_guard — one per failure mode it exists to catch.

Each case is a real hazard this repo has already paid for, not a hypothetical:
a dropped definition, an edited body smuggled into a "code moved" diff, a silently
duplicated name (69 exported types from an original 66), a decorator lost to
line-span extraction (16 of 20 `@override_settings`, 13 broken tests), and a
re-export that ruff tidied away while tests still reached it through the module.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

GUARD = Path(__file__).parent.parent / 'refactor_guard.py'

ORIGINAL = """
import os

CONST = 3


def alpha(x):
    return x + 1


def beta(y):
    return y * 2


class Thing:
    def method(self):
        return 'thing'
"""


class GuardTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.sig = os.path.join(self.tmp, 'sig.json')
        self.orig = Path(self.tmp) / 'original.py'
        self.orig.write_text(ORIGINAL)

    def _run(self, *args):
        proc = subprocess.run([sys.executable, str(GUARD), *args], capture_output=True, text=True)
        return proc.returncode, proc.stdout + proc.stderr

    def _capture(self):
        rc, out = self._run('capture', str(self.orig), '--out', self.sig)
        self.assertEqual(rc, 0, out)
        return out

    def _verify(self, *extra):
        return self._run('verify', self.tmp, '--sig', self.sig, *extra)

    # ── the happy path ────────────────────────────────────────────────────
    def test_a_clean_split_passes(self):
        """Definitions moved to siblings, none edited: the whole point."""
        self._capture()
        self.orig.write_text('import os\n\nCONST = 3\n\n\ndef alpha(x):\n    return x + 1\n')
        (Path(self.tmp) / 'sib.py').write_text(
            "def beta(y):\n    return y * 2\n\n\nclass Thing:\n    def method(self):\n        return 'thing'\n"
        )
        rc, out = self._verify()
        self.assertEqual(rc, 0, out)
        self.assertIn('every definition survived', out)

    def test_relocation_and_reformatting_are_invisible(self):
        """Hashing is structural, so reordering and reindenting must not register."""
        self._capture()
        self.orig.write_text(
            "class Thing:\n\n    def method(self):\n\n        return 'thing'\n\n\n"
            'def beta(y):\n    return y * 2\n\n\ndef alpha(x):\n    return x + 1\n'
        )
        rc, out = self._verify()
        self.assertEqual(rc, 0, out)

    # ── the failure modes ─────────────────────────────────────────────────
    def test_a_dropped_definition_is_caught(self):
        self._capture()
        self.orig.write_text('def alpha(x):\n    return x + 1\n')
        rc, out = self._verify()
        self.assertEqual(rc, 1)
        self.assertIn('MISSING', out)
        self.assertIn('beta', out)

    def test_a_capture_reads_relative_paths_under_its_root(self):
        """Capturing the base tree with repo-relative paths must read THAT tree, not the
        working copy: otherwise the split is compared with itself and every edit passes."""
        base = Path(self.tmp) / 'base'
        base.mkdir()
        (base / 'original.py').write_text(ORIGINAL)
        self.orig.write_text(ORIGINAL.replace('return y * 2', 'return y * 3'))
        cwd = os.getcwd()
        os.chdir(self.tmp)  # the working copy's original.py is the edited one
        try:
            rc, out = self._run('capture', 'original.py', '--root', str(base), '--out', self.sig)
        finally:
            os.chdir(cwd)
        self.assertEqual(rc, 0, out)
        rc, out = self._run('verify', str(self.orig), '--sig', self.sig)
        self.assertEqual(rc, 1, out)
        self.assertIn('beta', out)

    def test_an_edited_body_is_caught(self):
        """A split must not edit. This is the check that stops a behaviour
        change riding along inside a diff that reads as pure relocation."""
        self._capture()
        self.orig.write_text(ORIGINAL.replace('return y * 2', 'return y * 3'))
        rc, out = self._verify()
        self.assertEqual(rc, 1)
        self.assertIn('CHANGED', out)
        self.assertIn('beta', out)

    def test_a_duplicated_definition_is_caught(self):
        """69 exported types from an original 66. A set comparison calls this a
        pass, because every original name is still present — twice."""
        self._capture()
        (Path(self.tmp) / 'copy.py').write_text('def beta(y):\n    return y * 2\n')
        rc, out = self._verify()
        self.assertEqual(rc, 1)
        self.assertIn('DUPLICATED', out)
        self.assertIn('beta', out)

    def test_a_lost_decorator_is_caught(self):
        """`ClassDef.lineno` points at `class`, not at the decorator above it.
        Extraction by line span silently drops decorators; the node carries them."""
        self.orig.write_text('import os\n\n\n@staticmethod\ndef alpha(x):\n    return x + 1\n')
        self._capture()
        self.orig.write_text('import os\n\n\ndef alpha(x):\n    return x + 1\n')
        rc, out = self._verify()
        self.assertEqual(rc, 1)
        # Reported under its own verdict — the body is byte-identical, only the
        # decorator vanished, and saying so is the difference between "someone
        # edited this" and "line-span extraction ate the decorator again".
        self.assertIn('DECORATORS', out)
        self.assertIn('alpha', out)

    def test_requalifying_a_call_through_the_parent_is_not_an_edit(self):
        """This repo's split pattern rewrites `helper()` to `original.helper()` in
        every moved body. That is the move, not a change — 111 of 151 definitions
        in the landed web.py split. Reporting it as CHANGED buries the real ones."""
        self.orig.write_text(
            'def helper(x):\n    return x\n\n\ndef alpha(x):\n    return helper(x) + 1\n'
        )
        self._capture()
        self.orig.write_text('def helper(x):\n    return x\n')
        (Path(self.tmp) / 'sib.py').write_text(
            'import original\n\n\ndef alpha(x):\n    return original.helper(x) + 1\n'
        )
        rc, out = self._verify()
        self.assertEqual(rc, 0, out)
        self.assertIn('REQUALIFIED', out)

    def test_normalisation_is_symmetric_across_both_sides(self):
        """The prefix set must be the same before and after.

        An earlier version stripped every sibling module stem in the verify
        directory but only the captured module's own stem at capture time. An
        untouched `helper.foo()` was therefore normalised away on one side only,
        and five byte-identical functions were reported as edited. A comparison
        whose two sides are normalised differently measures nothing.
        """
        self.orig.write_text('import helper\n\n\ndef alpha(x):\n    return helper.foo(x)\n')
        (Path(self.tmp) / 'helper.py').write_text('def foo(x):\n    return x\n')
        self._capture()
        # alpha moves to a sibling; its call to `helper.foo` is untouched.
        self.orig.write_text('')
        (Path(self.tmp) / 'sib.py').write_text(
            'import helper\n\n\ndef alpha(x):\n    return helper.foo(x)\n'
        )
        rc, out = self._verify()
        self.assertEqual(rc, 0, out)

    def test_a_real_edit_hiding_among_requalified_calls_is_still_caught(self):
        """The check that keeps requalification from becoming a blind spot."""
        self.orig.write_text(
            'def helper(x):\n    return x\n\n\ndef alpha(x):\n    return helper(x) + 1\n'
        )
        self._capture()
        self.orig.write_text('def helper(x):\n    return x\n')
        (Path(self.tmp) / 'sib.py').write_text(
            'import original\n\n\ndef alpha(x):\n    return original.helper(x) + 99\n'
        )
        rc, out = self._verify()
        self.assertEqual(rc, 1)
        self.assertIn('CHANGED', out)

    def test_methods_are_tracked_by_qualified_name(self):
        self._capture()
        sig = json.loads(Path(self.sig).read_text())
        self.assertIn('Thing.method', sig['defs'])
        self.assertIn('Thing', sig['defs'])

    # ── the re-export trap ────────────────────────────────────────────────
    def test_a_name_reached_through_the_module_must_stay_bound(self):
        """ruff F401 strips an import once its last direct caller moves out — but
        tests reach it THROUGH the module. Losing the binding is invisible to a
        definition census, which is why UNBOUND is a separate verdict."""
        self.orig.write_text('from helper import shared\n\n\ndef alpha(x):\n    return shared(x)\n')
        caller = Path(self.tmp) / 'caller.py'
        caller.write_text('import original\n\n\ndef go():\n    return original.shared(1)\n')
        self._capture()
        self.orig.write_text('def alpha(x):\n    return x\n')
        rc, out = self._verify('--scope', self.tmp)
        self.assertEqual(rc, 1)
        self.assertIn('UNBOUND', out)
        self.assertIn('shared', out)

    def test_a_patch_target_string_counts_as_reaching_through(self):
        """`patch('original.shared')` binds nothing a grep of imports can see."""
        self.orig.write_text('from helper import shared\n\n\ndef alpha(x):\n    return shared(x)\n')
        (Path(self.tmp) / 'test_it.py').write_text(
            "def test_x():\n    with patch('original.shared'):\n        pass\n"
        )
        self._capture()
        self.orig.write_text('def alpha(x):\n    return x\n')
        rc, out = self._verify('--scope', self.tmp)
        self.assertEqual(rc, 1)
        self.assertIn('shared', out)

    def test_a_name_reached_through_an_ALIASED_module_is_still_seen(self):
        """`import original as orig` then `orig.shared` — the same reach, one
        alias away. Missing this let `route_enum` lose its binding in the
        preview_engine split with UNBOUND reporting nothing, and the failure
        surfaced as an unrelated test erroring in CI."""
        self.orig.write_text('from helper import shared\n\n\ndef alpha(x):\n    return shared(x)\n')
        (Path(self.tmp) / 'caller.py').write_text(
            'import original as orig\n\n\ndef go():\n    return orig.shared(1)\n'
        )
        self._capture()
        self.orig.write_text('def alpha(x):\n    return x\n')
        rc, out = self._verify('--scope', self.tmp)
        self.assertEqual(rc, 1)
        self.assertIn('UNBOUND', out)
        self.assertIn('shared', out)

    def test_unbound_reads_the_POST_split_module_not_the_captured_path(self):
        """Capture from a copy elsewhere, verify the tree — the normal workflow.

        The check used to re-read the CAPTURED path, so with the usual
        `git show main:path > /tmp/orig.py` it compared the original against
        itself and reported nothing however badly the split broke bindings. A
        check that cannot fail is worse than none: it is a green light.

        The copy must keep the original FILENAME — that is how the module is
        matched back to the tree.
        """
        source = Path(self.tmp) / 'src'
        source.mkdir()
        body = 'def alpha(x):\n    return x\n'
        (source / 'original.py').write_text('from helper import shared\n\n\n' + body)
        (source / 'caller.py').write_text(
            'import original\n\n\ndef go():\n    return original.shared(1)\n'
        )
        snap_dir = Path(self.tmp) / 'snap'
        snap_dir.mkdir()
        (snap_dir / 'original.py').write_text((source / 'original.py').read_text())
        rc, out = self._run('capture', str(snap_dir / 'original.py'), '--out', self.sig)
        self.assertEqual(rc, 0, out)
        # the split drops the re-export and moves nothing else; the snapshot is untouched
        (source / 'original.py').write_text(body)
        rc, out = self._run('verify', str(source), '--sig', self.sig, '--scope', str(source))
        self.assertEqual(rc, 1, out)
        self.assertIn('UNBOUND', out)
        self.assertIn('shared', out)

    # ── operational ───────────────────────────────────────────────────────
    def test_capture_of_nothing_fails_loudly(self):
        """A capture that silently matched no files would make every later
        verify vacuously green — the worst possible failure for a proof tool."""
        empty = tempfile.mkdtemp()
        rc, out = self._run('capture', empty, '--out', self.sig)
        self.assertEqual(rc, 2)
        self.assertIn('nothing to capture', out)

    def test_an_unparseable_file_is_reported_not_swallowed(self):
        self._capture()
        (Path(self.tmp) / 'broken.py').write_text('def (:\n')
        rc, out = self._verify()
        self.assertIn('unparseable', out)


if __name__ == '__main__':
    unittest.main()
