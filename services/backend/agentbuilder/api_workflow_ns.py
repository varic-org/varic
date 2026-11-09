"""Late-bound view of the `agentbuilder.api_workflow` module namespace.

api_workflow.py was one 1,251-line module, so every route handler reached its
ownership lookups, row shapers and credential helpers through a single set of
globals. Two suites depend on that being live:

    patch('agentbuilder.api_workflow._slack_dedup_seen', return_value=True)
    patch('agentbuilder.api_workflow._github_token', return_value='tok')

(`test_slack_webhook`, and `devtools.tests.test_stream_changes`), and the code that must
SEE those patches is inside the route modules.

Importing those helpers by value into a route module (`from .api_workflow import
_github_token`) would freeze them at import time and silently defeat every such
patch — the tests would keep passing while pinning nothing. So lifted code calls
back through `aw`, which resolves the attribute on the live module object at CALL
time, exactly as a plain global load did.

The import is deferred into __getattr__ rather than done at module scope because
api_workflow.py imports these route modules to register their routes: a
module-level `from . import api_workflow` would be a hard cycle.

`router` is the one name read through this view at MODULE scope (`router =
aw.router`), and that is safe for a reason worth stating: api_workflow.py binds
`router` before it reaches its route-module imports. Reading it there — rather than
writing `@aw.router.get(...)` — is also what keeps every decorator byte-identical.

Mirrors agentbuilder/rb_ns.py, which documents the same hazard for run_builder.
"""


class _ApiWorkflowNamespace:
    __slots__ = ()

    def __repr__(self):
        return '<agentbuilder.api_workflow namespace>'

    def __getattr__(self, name):
        from . import api_workflow

        return getattr(api_workflow, name)


aw = _ApiWorkflowNamespace()
