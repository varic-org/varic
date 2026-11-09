"""Shared fixtures for the `test_grep_honesty*` suites, and the engine pin they all run under.

The needle, the elapsed pattern and the `_write` helper all lived at the top of
`test_grep_honesty.py`. They live here so its topic siblings can share them; this module is
not named `test_*`, so unittest never collects it.

There is one copy of the tools now: `llm_core.tools`, run by desktop chat locally and by the
box's executor for cloud chat. The cloud plane's own `devtools.tools` was deleted with the
backend clone (PR14).
"""

import os
import re
from pathlib import Path

from llm_core import tools as orch_tools

SERVICES = Path(__file__).resolve().parents[3]

__all__ = [
    'SERVICES',
    'cloud_api_source',
    '_ELAPSED_RE',
    '_NEEDLE',
    '_RG_SPEC',
    '_write',
    'set_up_module',
    'tear_down_module',
]


_NEEDLE = 'Project details set to default'


def cloud_api_source():
    """Every module of `devtools/api/` as one haystack, for a suite that lifts a constant
    by AST instead of importing Django."""
    pkg = SERVICES / 'backend' / 'devtools' / 'api'
    files = [pkg / '__init__.py'] + sorted(p for p in pkg.glob('*.py') if p.name != '__init__.py')
    return '\n'.join(p.read_text() for p in files)


#: `in 1.2s` — the elapsed reading, the one part of a result that legitimately differs
#: between two runs of identical code.
_ELAPSED_RE = re.compile(r'in \d+\.\d+s')


def _write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')


# ── THE ENGINE PIN ────────────────────────────────────────────────────────────
# Every legacy case in these suites pins the PYTHON engine, in ONE place. Their
# deterministic seams — the _FireOnDemand timer, the should_show_in_tree gate, the two-tick
# clocks — are seams of the walk, which an auto-selected rg engine never constructs; on a
# dev machine with a ripgrep-capable binary on PATH the suites would otherwise assert walk
# internals against rg output. The rg engine's own cases (test_grep_honesty_rg) opt back in
# per test.
#
# The save/restore is a STACK, not the single module global it was: six modules now call
# these same two functions, and a value must be restored by the module that saved it. What
# the OPERATOR had exported before is still honoured — an unconditional pop destroyed an
# external pin for every later module in a same-process discover run (found adversarially).
_PINS = []


def set_up_module():
    _PINS.append(os.environ.get('VARIC_GREP_ENGINE'))
    os.environ['VARIC_GREP_ENGINE'] = 'python'


def tear_down_module():
    prior = _PINS.pop()
    if prior is None:
        os.environ.pop('VARIC_GREP_ENGINE', None)
    else:
        os.environ['VARIC_GREP_ENGINE'] = prior


#: Probed once at import: truthy when a real `rg` or the claude binary answers as
#: ripgrep. The rg cases SKIP rather than fake when it is absent — a suite that fakes
#: rg proves nothing about rg (BUILDING_SMART_FEATURES R1, applied to a binary).
_RG_SPEC = orch_tools._rg_spec()
