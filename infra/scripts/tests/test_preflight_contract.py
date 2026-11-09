"""Every suite preflight NAMES must still exist.

The sibling of test_docs_contract: existence/resolvability only, never content.

WHY THIS EXISTS. `preflight.sh` enumerates its suites by dotted module name
(`-m unittest runner.tests.test_tether`) rather than discovering them. That
is deliberate — it owns real-stack journeys that cannot be discovered — but it
means the gate holds ~85 hard-coded references into a tree that gets refactored.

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

# `-m unittest <dotted.module>` — the module form. `discover -s <dir>` is handled
# separately below; a bare `-m unittest discover` never names a module.
_UNITTEST_MOD = re.compile(r'-m\s+unittest\s+(?!discover\b)([A-Za-z_][\w.]*)')
# `-m unittest discover -s <dir> -p <pattern>` — the directory must exist.
_DISCOVER_DIR = re.compile(r'-m\s+unittest\s+discover\s+-s\s+([^\s\'"]+)')
_DOTTED = re.compile(r'^[A-Za-z_][\w.]*$')


def _backend_suites(text):
    """Django suite names passed to backend_tests.sh.

    Not one regex: most invocations continue onto the next line with a trailing
    `\\`, so the names are not on the line that says `backend_tests.sh`. Join the
    continuations first, then read the tokens after the script name. Anchoring on
    `run ` matters — the same string appears in prose comments, and matching those
    turned English words ("boots", "throwaway") into module names."""
    joined = text.replace('\\\n', ' ')
    out = set()
    for line in joined.splitlines():
        stripped = line.strip()
        if not stripped.startswith('run ') or 'backend_tests.sh' not in stripped:
            continue
        tail = stripped.split('backend_tests.sh', 1)[1].lstrip('"\' ')
        for tok in tail.split():
            tok = tok.strip('"\'')
            if tok.startswith('#'):
                break
            if _DOTTED.match(tok):
                out.add(tok)
    return out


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
        named = sorted(set(_UNITTEST_MOD.findall(text)))
        # Guard the guard: if the parse finds nothing, the regex has rotted
        # against a rewritten preflight and this test would pass vacuously.
        # One name per `-m unittest` call (the regex takes the first module of a row), so
        # this counts rows, and it fell from 60-odd when the orchestrator's rows went.
        self.assertGreater(
            len(named),
            20,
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
        # pass over an empty set. Six distinct scripts today.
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

    def test_every_backend_suite_named_by_preflight_exists(self):
        named = _backend_suites(_preflight_text())
        self.assertGreater(
            len(named), 5, f'parsed only {len(named)} backend suites — parse rotted?'
        )
        base = os.path.join(SERVICES, 'backend')
        missing = sorted(m for m in named if not _resolves(m, base))
        self.assertEqual(
            [],
            missing,
            'preflight.sh names Django suites that do not exist:\n  ' + '\n  '.join(missing),
        )

    def test_every_discover_directory_named_by_preflight_exists(self):
        text = _preflight_text()
        dirs = sorted(set(_DISCOVER_DIR.findall(text)))
        missing = [
            d
            for d in dirs
            if not os.path.isdir(os.path.join(ROOT, d.replace('$ROOT/', '').lstrip('/')))
        ]
        self.assertEqual(
            [],
            missing,
            'preflight.sh discovers directories that do not exist:\n  ' + '\n  '.join(missing),
        )


if __name__ == '__main__':
    unittest.main()
