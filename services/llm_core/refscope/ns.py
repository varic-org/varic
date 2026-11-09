"""Late-bound view of `orchestrator.llm.refscope`, for its split siblings.

`refscope.py` keeps the family's import surface and re-exports the siblings; the
siblings reach everything they need back through this view rather than importing it
by value.

Two reasons, and the second is the one that costs:

1. `refscope` imports the siblings to re-export them, so a module-scope
   `from . import refscope` inside a sibling would be a hard cycle. The import here
   is deferred into `__getattr__`, which runs long after both modules have finished
   loading.

2. Importing a name by value freezes it at import time, and this module is the git
   seam of every stream chat — the place a future test WILL reach for when it needs
   to fake a git failure without a repo on disk. `chat_scope`, `tools_read`,
   `tools_grep` and four `test_chat_branch_scope_*` suites already address it by
   module attribute (`refscope.branch_scope`, `tools.refscope.read_text`,
   `refscope.ENGINE_NAME`). A sibling holding its own frozen reference would leave
   such a patch unseen: the test would keep passing while pinning nothing. The view
   therefore covers every name the module binds, not only the ones it defines.

Two names are deliberately NOT reached through here, and both would be bugs if they
were. `_GIT_TIMEOUT_S` is `_git_read`'s DEFAULT ARGUMENT, evaluated at import time
when the parent is still half built — it lives in `refscope_git` beside its one
reader. And `refscope_git` is the family LEAF: it imports nothing from its siblings,
so the three modules that shell out to git cannot cycle through it.

Resolving through `__getattr__` on every access is exactly what a module-global load
did before the split, so behaviour is unchanged.
"""


class _RefscopeNamespace:
    __slots__ = ()

    def __repr__(self):
        return '<orchestrator.llm.refscope namespace>'

    def __getattr__(self, name: str):
        from .. import refscope as _parent

        return getattr(_parent, name)


refscope = _RefscopeNamespace()
