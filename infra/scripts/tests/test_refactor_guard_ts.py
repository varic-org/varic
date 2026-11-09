"""Tests for refactor_guard_ts.mjs, driven from Python so the unit gate runs them.

`test_gate.py` discovers `test_*.py`; a `.mjs` test would never be executed by CI,
and a proof tool nothing exercises is a proof tool nobody should trust. Each case
is a failure mode that has actually happened here — most of all the one that
stopped the frontend work: regex-splitting `devtoolsService.ts` produced 69
exported types from an original 66, three of them silent duplicates.
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

GUARD = Path(__file__).resolve().parent.parent / 'refactor_guard_ts.mjs'
REPO = GUARD.parent.parent.parent
NODE = shutil.which('node')

ORIGINAL = """
import { thing } from './thing'

export interface Widget {
  id: string
  label: string
}

export type Mode = 'plan' | 'build'

export const DEFAULT_MODE: Mode = 'plan'

export function render(w: Widget): string {
  return `${w.id}:${w.label}`
}

function internal(x: number): number {
  return x * 2
}

export class Panel {
  constructor(public readonly w: Widget) {}
}
"""


@unittest.skipIf(NODE is None, 'node is not on PATH')
class RefactorGuardTsTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.sig = os.path.join(self.tmp, 'sig.json')
        self.orig = Path(self.tmp) / 'original.ts'
        self.orig.write_text(ORIGINAL)

    def _run(self, *args):
        proc = subprocess.run(
            [NODE, str(GUARD), *args], capture_output=True, text=True, cwd=str(REPO)
        )
        return proc.returncode, proc.stdout + proc.stderr

    def _capture(self):
        rc, out = self._run('capture', str(self.orig), '--out', self.sig)
        self.assertEqual(rc, 0, out)
        return out

    def test_it_sees_every_kind_of_top_level_declaration(self):
        """interface, type alias, const, function, class — and the un-exported one."""
        self._capture()
        defs = json.loads(Path(self.sig).read_text())['defs']
        for name in ('Widget', 'Mode', 'DEFAULT_MODE', 'render', 'internal', 'Panel'):
            self.assertIn(name, defs)
        self.assertTrue(defs['Widget']['exported'])
        self.assertFalse(defs['internal']['exported'])

    def test_a_clean_split_passes(self):
        self._capture()
        self.orig.write_text(
            "import { thing } from './thing'\n\n"
            'export interface Widget {\n  id: string\n  label: string\n}\n\n'
            "export type Mode = 'plan' | 'build'\n\nexport const DEFAULT_MODE: Mode = 'plan'\n"
        )
        (Path(self.tmp) / 'render.ts').write_text(
            'export function render(w: Widget): string {\n  return `${w.id}:${w.label}`\n}\n\n'
            'function internal(x: number): number {\n  return x * 2\n}\n\n'
            'export class Panel {\n  constructor(public readonly w: Widget) {}\n}\n'
        )
        rc, out = self._run('verify', self.tmp, '--sig', self.sig)
        self.assertEqual(rc, 0, out)
        self.assertIn('every declaration survived', out)

    def test_reformatting_is_invisible(self):
        """Hashing re-emits through the printer, so indentation and comments move
        freely. A tool that flagged formatting would be ignored within a day."""
        self._capture()
        self.orig.write_text(
            ORIGINAL.replace('  id: string', '\n    id: string').replace('\n\n', '\n\n\n')
        )
        rc, out = self._run('verify', self.tmp, '--sig', self.sig)
        self.assertEqual(rc, 0, out)

    def test_a_dropped_declaration_is_caught(self):
        self._capture()
        self.orig.write_text(ORIGINAL.replace("export type Mode = 'plan' | 'build'", ''))
        rc, out = self._run('verify', self.tmp, '--sig', self.sig)
        self.assertEqual(rc, 1)
        self.assertIn('MISSING', out)
        self.assertIn('Mode', out)

    def test_a_duplicated_type_is_caught(self):
        """69 exported types from an original 66 — the failure that stopped the
        frontend split. Every original name is still present, three of them twice,
        so a count of names alone reports success."""
        self._capture()
        (Path(self.tmp) / 'copy.ts').write_text("export type Mode = 'plan' | 'build'\n")
        rc, out = self._run('verify', self.tmp, '--sig', self.sig)
        self.assertEqual(rc, 1)
        self.assertIn('DUPLICATED', out)
        self.assertIn('Mode', out)

    def test_an_edited_body_is_caught(self):
        self._capture()
        self.orig.write_text(ORIGINAL.replace('return x * 2', 'return x * 3'))
        rc, out = self._run('verify', self.tmp, '--sig', self.sig)
        self.assertEqual(rc, 1)
        self.assertIn('CHANGED', out)
        self.assertIn('internal', out)

    def test_losing_the_export_keyword_is_caught(self):
        """It survived, it is byte-identical, and every import site is now broken.
        A declaration census alone cannot see this."""
        self._capture()
        self.orig.write_text(ORIGINAL.replace('export function render', 'function render'))
        rc, out = self._run('verify', self.tmp, '--sig', self.sig)
        self.assertEqual(rc, 1)
        self.assertIn('UNEXPORTED', out)
        self.assertIn('render', out)

    def test_each_name_in_a_multi_declarator_statement_counts(self):
        """`export const a = 1, b = 2` is two declarations. Dropping one must not
        read as a single intact statement."""
        self.orig.write_text('export const a = 1,\n  b = 2\n')
        self._capture()
        defs = json.loads(Path(self.sig).read_text())['defs']
        self.assertIn('a', defs)
        self.assertIn('b', defs)
        self.orig.write_text('export const a = 1\n')
        rc, out = self._run('verify', self.tmp, '--sig', self.sig)
        self.assertEqual(rc, 1)
        self.assertIn('b', out)

    def test_tsx_parses_as_tsx(self):
        """A .tsx file parsed as .ts fails on the first JSX tag — silently, as a
        parse error that yields zero declarations and a vacuously green verify."""
        tsx = Path(self.tmp) / 'comp.tsx'
        tsx.write_text('export const Btn = () => <button>hi</button>\n')
        rc, out = self._run('capture', str(tsx), '--out', self.sig)
        self.assertEqual(rc, 0, out)
        self.assertIn('Btn', json.loads(Path(self.sig).read_text())['defs'])

    def test_capture_of_nothing_fails_loudly(self):
        empty = tempfile.mkdtemp()
        rc, out = self._run('capture', empty, '--out', self.sig)
        self.assertEqual(rc, 2)
        self.assertIn('nothing to capture', out)


if __name__ == '__main__':
    unittest.main()
