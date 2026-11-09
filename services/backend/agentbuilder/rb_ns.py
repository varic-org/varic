"""Late-bound view of the `agentbuilder.run_builder` module namespace.

run_builder.py was one 2,100-line module, so every node executor reached its
helpers through a single set of globals. The tests depend on that being live:

    patch('agentbuilder.run_builder._review_diff', return_value=_REVIEW)

is used by test_agent_model_required, test_builder_review and the
cloud_degradation family (its harness and two of its siblings), and the code that
must SEE that patch is inside the executor classes.

Importing those helpers by value into a sibling (`from .run_builder import
_review_diff`) would freeze them at import time and silently defeat every such
patch — the tests would keep passing while pinning nothing. So lifted code calls
back through `rb`, which resolves the attribute on the live module object at CALL
time, exactly as a plain global load did.

The import is deferred into __getattr__ rather than done at module scope because
run_builder.py imports these siblings to build its executor registry: a
module-level `from . import run_builder` would be a hard cycle.

Mirrors services/orchestrator/preview_ns.py, which documents the same hazard.
"""


class _RunBuilderNamespace:
    __slots__ = ()

    def __repr__(self):
        return '<agentbuilder.run_builder namespace>'

    def __getattr__(self, name):
        from . import run_builder

        return getattr(run_builder, name)


rb = _RunBuilderNamespace()
