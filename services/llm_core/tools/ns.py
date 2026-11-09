"""Late-bound view of `orchestrator.llm.tools`, for its split siblings.

`tools.py` keeps the family's import surface and re-exports the siblings; the siblings
reach everything they need back through this view rather than importing it by value.

Two reasons, and the second is the one that costs:

1. `tools` imports the siblings to re-export them, so a module-scope
   `from . import tools` inside a sibling would be a hard cycle. The import here is
   deferred into `__getattr__`, which runs long after both modules have finished
   loading.

2. Importing a name by value freezes it at import time, and the tests for this module
   patch names on the PARENT — `orch_tools.time = _Clock` in the budget and rg suites,
   `orch_tools.should_show_in_tree = _gate` and `orch_tools.threading.Timer =
   _FireOnDemand` in the timeout harness. A sibling holding its own frozen reference
   would never see any of them: the test would keep passing while pinning nothing,
   which is worse than failing, and this bit 5 of the first 12 splits in this repo.
   The view therefore covers every name the module binds — defs, constants AND
   imports — not only the ones it defines.

Two names are deliberately NOT reached through here, and both would be bugs if they
were. `_rg_probe` is a module global rebound through `global` inside `tools_rg`, so a
write routed through the parent would land on a re-exported copy; and `_UNSET` is a
default-argument sentinel evaluated at IMPORT time, when the parent is still half
built — it is imported by value, which is also what its identity semantics want.

Resolving through `__getattr__` on every access is exactly what a module-global load
did before the split, so behaviour is unchanged.
"""


class _ToolsNamespace:
    __slots__ = ()

    def __repr__(self):
        return '<orchestrator.llm.tools namespace>'

    def __getattr__(self, name: str):
        from .. import tools as _parent

        return getattr(_parent, name)


tools = _ToolsNamespace()
