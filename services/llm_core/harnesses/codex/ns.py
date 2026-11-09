"""Late-bound view of `orchestrator.llm.codex_runner`, for its split siblings.

`codex_runner.py` keeps the family's import surface and re-exports the siblings; the
siblings reach everything they need back through this view rather than importing it
by value.

Two reasons, and the second is the one that costs:

1. `codex_runner` imports the siblings to re-export them, so a module-scope
   `from . import codex_runner` inside a sibling would be a hard cycle. The import
   here is deferred into `__getattr__`, which runs long after both modules have
   finished loading.

2. Importing a name by value freezes it at import time, and this runner's suites
   patch THROUGH the parent module: `mock.patch.object(codex_runner.subprocess,
   'Popen', ...)` in `codex_runner_harness`, `mock.patch.object(
   codex_runner.codex_env, 'prepare_codex_home', ...)` in `test_codex_runner_spawn`,
   and — the one that would go silently wrong — `agent_sdk.COMPLETION_TOTAL_S`,
   rebound by assignment in `test_preview_timeout` and read by `run_completion`
   through this module's `agent_sdk` binding. A sibling holding its own frozen
   reference would leave those unseen: the test would keep passing while pinning
   nothing. The view therefore covers every name the module binds — the imported
   MODULES included — not only the ones it defines.

The name is `cx`, not `codex_runner`: a sibling that imported `codex_runner` under
its own name would shadow nothing today but reads as the real module, and the two
other runner families use the same two-letter shape.

Resolving through `__getattr__` on every access is exactly what a module-global load
did before the split, so behaviour is unchanged.
"""


class _CodexRunnerNamespace:
    __slots__ = ()

    def __repr__(self):
        return '<orchestrator.llm.codex_runner namespace>'

    def __getattr__(self, name: str):
        from . import runner as _parent

        return getattr(_parent, name)


cx = _CodexRunnerNamespace()
