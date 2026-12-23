"""Every suite preflight NAMES must still exist.

The sibling of test_docs_contract: existence/resolvability only, never content.

WHY THIS EXISTS. `preflight.sh` enumerates its suites by dotted module name
(`-m unittest runner.tests.test_tether`) rather than discovering them. That
is deliberate — it owns real-stack journeys that cannot be discovered — but it
means the gate holds dozens of hard-coded references into a tree that gets refactored.

A gate that names a file does not fail when the code moves. It keeps passing and
STOPS CHECKING. That is strictly worse than going red: red gets fixed, and a
green light that measures nothing gets trusted. The 2026-08 split marathon hit
this seven times in seven disguises; six failed loudly and the seventh
(`test_opencode_runner` naming a module that had moved) would have gone green
with zero coverage. `python -m unittest a.module.that.does.not.exist` exits
non-zero, so preflight itself does catch a vanished module — but only when
somebody runs the full ~40-minute gate, which is exactly what nobody does in the
middle of a refactor. This is the same check, in one second, in the unit suite.

Run: python3 -m unittest test_preflight_contract
"""

import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
SERVICES = os.path.join(ROOT, 'services')
PREFLIGHT = os.path.join(ROOT, 'infra', 'scripts', 'preflight.sh')

# `-m unittest <mod> [<mod> ...]`, continuation lines joined first: every module of a
# multi-line row is named, and a row whose first module sits on the next line is still read.
_UNITTEST_ROW = re.compile(r'-m[ \t]+unittest((?:[ \t]+[A-Za-z_][\w.]*)+)')


def _unittest_modules(text):
    joined = text.replace('\\\n', ' ')
    return {m for row in _UNITTEST_ROW.findall(joined) for m in row.split()}


def _code_lines(text):
    return [line for line in text.splitlines() if not line.lstrip().startswith('#')]


def _preflight_text():
    with open(PREFLIGHT) as fh:
        return fh.read()


def _module_to_path(dotted, base):
    """`a.b.test_c` -> `<base>/a/b/test_c.py`. A package (`a/b/test_c/__init__.py`)
    counts too — unittest accepts either."""
    rel = dotted.replace('.', os.sep)
    return (
        os.path.join(base, rel + '.py'),
        os.path.join(base, rel, '__init__.py'),
    )


def _resolves(dotted, base):
    """True if `dotted` names a module that exists on disk.

    unittest accepts `pkg.module.Class.test_method`, so trailing segments are not
    path components — walk the prefixes longest-first and accept the first that is
    a real MODULE FILE.

    A package prefix is accepted ONLY when it is the whole name. This is the bit
    that makes the check able to fail at all: the first cut of it accepted any
    resolving prefix, so `runner.tests.test_plans_MOVED` matched the
    `runner/tests/` package and passed. Every renamed module under an
    existing package would have sailed through — a green light measuring nothing,
    which is the exact defect this module was written to prevent."""
    parts = dotted.split('.')
    for cut in range(len(parts), 1, -1):
        mod_py, pkg_init = _module_to_path('.'.join(parts[:cut]), base)
        if os.path.isfile(mod_py):
            return True
        if os.path.isfile(pkg_init):
            # A package with segments still to its right means those segments were
            # supposed to be a module under it, and there is no such module.
            return cut == len(parts)
    return False


class PreflightNamesResolveTest(unittest.TestCase):
    """The gate may not reference a module that no longer exists."""

    def test_every_unittest_module_named_by_preflight_exists(self):
        text = _preflight_text()
        named = sorted(_unittest_modules(text))
        # Guard the guard: if the parse finds nothing, the regex has rotted
        # against a rewritten preflight and this test would pass vacuously.
        # 17 today: the journeys, the live database engines, agents_core and the runtime batch.
        self.assertGreater(
            len(named),
            10,
            f'parsed only {len(named)} module names from preflight.sh — regex rotted?',
        )
        # `services/` is the import root; the journeys are named from the repo root.
        missing = [m for m in named if not (_resolves(m, SERVICES) or _resolves(m, ROOT))]
        self.assertEqual(
            [],
            missing,
            'preflight.sh names unittest modules that do not exist — the gate still '
            'goes green and silently stops running them:\n  ' + '\n  '.join(missing),
        )

    def test_every_script_named_by_preflight_exists(self):
        """The other half of the same promise, and the half that was missing.

        `run` cells invoke two kinds of thing: a dotted unittest module (above) and a
        SCRIPT path. Only the modules were checked, so deleting a script left its cell
        sitting there — preflight went red in CI with a bare non-zero exit, from a gate
        that had no way to say which line was stale. Found exactly that way on 2026-09-20,
        when the preview removal deleted `infra/scripts/e2e_preview_live.py` and left its
        cell behind.
        """
        text = _preflight_text()
        # Both spellings preflight actually uses: "$ROOT/infra/scripts/x.py" and a bare
        # repo-relative infra/scripts/x.py (the latter appears in its own prose and in the
        # two gates it shells out to).
        named = sorted(
            set(re.findall(r'(?:\$ROOT/)?(infra/scripts/[\w./-]+\.(?:py|sh|mjs))', text))
        )
        # Guard the guard, same rule as above: a regex that stops matching would make this
        # pass over an empty set. Nine distinct scripts today.
        self.assertGreater(
            len(named),
            4,
            f'parsed only {len(named)} script paths from preflight.sh — regex rotted?',
        )
        missing = [s for s in named if not os.path.isfile(os.path.join(ROOT, s))]
        self.assertEqual(
            [],
            missing,
            'preflight.sh invokes scripts that do not exist — the cell fails with a bare '
            'exit code that names no cause:\n  ' + '\n  '.join(missing),
        )

    def test_preflight_runs_no_suite_test_gate_owns(self):
        """Django suites and discovered directories are test_gate.py's. Naming one here
        runs it twice and puts it back on the critical path of every CI run."""
        dup = [
            line.strip()
            for line in _code_lines(_preflight_text())
            if 'backend_tests.sh' in line or re.search(r'-m\s+unittest\s+discover\b', line)
        ]
        self.assertEqual([], dup, 'preflight.sh runs suites test_gate.py already runs')


if __name__ == '__main__':
    unittest.main()
