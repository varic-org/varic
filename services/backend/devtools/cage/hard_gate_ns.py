"""Late-bound view of `devtools.cage.hard_gate`, for its split siblings.

`hard_gate.py` keeps the family's import surface and re-exports the siblings; the
siblings reach everything they need back through this view rather than importing it by
value.

Two reasons, and the second is the one that costs:

1. `hard_gate` imports the siblings to re-export them, so a module-scope
   `from . import hard_gate` inside a sibling would be a hard cycle. The import here is
   deferred into `__getattr__`, which runs long after both modules have finished
   loading.

2. Importing a name by value freezes it at import time, and `test_hard_gate` patches on
   the PARENT: `mock.patch.object(hg, '_harness_json', ...)` before calling `hg._c7`,
   and `mock.patch.object(hg, 'CHECKS' / 'host_facts' / 'run_gate' / 'preflight', ...)`.
   A sibling holding its own frozen `_harness_json` would never see the mock — the
   check would spawn the real 900s cage harness and the test would keep passing while
   pinning nothing. The view therefore covers every name the module binds.

The names deliberately NOT reached through here are `Check`, `CHECKS` and the seven
`_cN` runners. `CHECKS` is assembled at MODULE SCOPE in `hard_gate_checks`, and a
view-routed read there would ask the half-built parent for a class it has not bound
yet, from inside its own import. `run_gate` — which is what the CHECKS patch is aimed
at — stays on the parent and reads its own global, so the patch still lands.

Resolving through `__getattr__` on every access is exactly what a module-global load
did before the split, so behaviour is unchanged.
"""


class _HardGateNamespace:
    __slots__ = ()

    def __repr__(self):
        return '<devtools.cage.hard_gate namespace>'

    def __getattr__(self, name: str):
        from . import hard_gate as _parent

        return getattr(_parent, name)


hg = _HardGateNamespace()
