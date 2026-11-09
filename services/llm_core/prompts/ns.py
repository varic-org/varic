"""Late-bound view of `orchestrator.llm.prompts`, for its split siblings.

`prompts.py` keeps the family's import surface and re-exports the siblings; the
siblings reach everything they need back through this view rather than importing it
by value.

Two reasons, and the second is the one that costs:

1. `prompts` imports the siblings to re-export them, so a module-scope
   `from . import prompts` inside a sibling would be a hard cycle. The import here is
   deferred into `__getattr__`, which runs long after both modules have finished
   loading.

2. Importing a name by value freezes it at import time. Nothing in the suite patches
   a name on `prompts` today — unlike `tools`, whose timeout harness rebinds
   `orch_tools.time` and `orch_tools.should_show_in_tree` — but the two modules are
   declared twins by their own headers and share a deny set that
   `test_deny_set_twins` compares, so the same patch appearing here later must find
   the same seam it finds there. The view therefore covers every name the module
   binds — defs, constants AND the imports (`refscope`, `should_show_in_tree`) — not
   only the ones it defines.

One name is deliberately NOT reached through here, and it would be a bug if it were.
`_UNSET` is a default-argument sentinel evaluated at IMPORT time, when the parent is
still half built, and its whole semantics are object identity — so
`prompts_tree`/`prompts_assemble` import it by value from `prompts_policy`, which is
the family LEAF and imports nothing back.

Resolving through `__getattr__` on every access is exactly what a module-global load
did before the split, so behaviour is unchanged.
"""


class _PromptsNamespace:
    __slots__ = ()

    def __repr__(self):
        return '<orchestrator.llm.prompts namespace>'

    def __getattr__(self, name: str):
        from .. import prompts as _parent

        return getattr(_parent, name)


prompts = _PromptsNamespace()
