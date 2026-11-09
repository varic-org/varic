"""Late-bound view of the `orchestrator.llm.agent_sdk` module namespace.

agent_sdk.py was one 2,736-line module, so every function in it reached every other
one — and every mutable tuning knob — through a single set of globals. The suite
depends on that: it rebinds `agent_sdk.COMPLETION_STALL_S`,
`agent_sdk.COMPLETION_TOTAL_S`, `agent_sdk._DISCONNECT_TIMEOUT_S`,
`agent_sdk._kill_cli_subprocess` and `agent_sdk._start_race_side`, and expects
whatever calls them to see the new value — wherever that caller now lives.

Importing those names BY VALUE into a sibling (`from .agent_sdk import
COMPLETION_STALL_S`) would freeze them at import time and defeat every one of those
patches SILENTLY: the test stays green while pinning nothing. So code lifted out of
agent_sdk.py reaches back through `sdk`, which resolves the attribute on the live
module object at CALL time — the same reach a plain global load had, patch included.

The import is deferred into __getattr__ rather than done at module scope because
agent_sdk.py imports these siblings to re-export them: a module-level
`from . import agent_sdk` would be a hard cycle, and would break the moment someone
imported a sibling before agent_sdk itself.

Same shape and same reason as orchestrator/preview_ns.py.
"""


class _AgentSDKNamespace:
    __slots__ = ()

    def __repr__(self):
        return '<orchestrator.llm.agent_sdk namespace>'

    def __getattr__(self, name):
        from . import agent_sdk

        return getattr(agent_sdk, name)


sdk = _AgentSDKNamespace()
