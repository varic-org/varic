"""llm_core — the model layer shared by every plane (docs/private/ONE_MODEL_LAYER_PLAN.md P1).

Extracted verbatim from services/orchestrator/llm/ on 2026-09-05 the way preview_core was:
call sites import `llm_core` directly; nothing here may import a web framework, Django or a
host. The generated model catalog is a sibling
(`model_catalog_gen.py`, one of three byte-identical trees, checked by gen_model_catalog.py).

NO HOST HOOKS. The three function-level imports that reached into the orchestrator for
ref-scoped reads now resolve inside the package (`refscope/changes.py`, `refscope/host_git.py`).
A host import at any depth is a design change (the injected-reader seam ONE_MODEL_LAYER §2
defers), not a convenience — the source-scan test pins this.
"""

import importlib as _importlib

#: Public module surface. The package is organised by SEAM — `providers/` (HTTP vendors),
#: `harnesses/` (CLI/SDK agents), plus prompts/tools/refscope/catalog/consul/runtime — but
#: call sites name a capability, not a location: `from llm_core import agent_sdk`. That
#: indirection is the point (docs/private/OSS_PLUGIN_RESTRUCTURE_PLAN.md §2): moving a module inside
#: the package is not a breaking change for anyone importing it from here.
#:
#: Resolution is LAZY, exactly as it was when these were sibling files: importing llm_core
#: must not drag in every vendor SDK, and a broken vendor must not break unrelated callers.
_ALIASES = {
    'agent_sdk': 'harnesses.claude.agent_sdk',
    'sdk_auth': 'harnesses.claude.auth',
    'sdk_result': 'harnesses.claude.result',
    'sdk_select': 'harnesses.claude.select',
    'sdk_tools': 'harnesses.claude.tools',
    'codex_runner': 'harnesses.codex.runner',
    'codex_events': 'harnesses.codex.events',
    'vendor_http': 'providers.vendor_http',
    'provider_target': 'providers.target',
    'vendor_complete': 'providers.vendor_complete',
    'vendor_tools': 'providers.vendor_tools',
    'prompts_chat': 'prompts.chat',
    'prompts_tree': 'prompts.tree',
    'tools_limits': 'tools.limits',
    'model_catalog_gen': 'catalog.model_catalog_gen',
    'endpoint_rows': 'catalog.endpoint_rows',
    'pricing': 'catalog.pricing',
    'tape': 'runtime.tape',
    'llm_log': 'runtime.llm_log',
    'scrub': 'runtime.scrub',
    'fileclass': 'runtime.fileclass',
}

#: `consul`, `prompts`, `refscope`, `sources` and `tools` are real subpackages and resolve on
#: their own.
__all__ = sorted(set(_ALIASES) | {'consul', 'prompts', 'refscope', 'sources', 'tools'})


def __getattr__(name):
    # An alias resolves to its new home; a real subpackage resolves to itself, so that
    # `llm_core.consul` works on attribute access and not only through an import statement.
    target = _ALIASES.get(name) or (name if name in __all__ else None)
    if target is None:
        raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
    module = _importlib.import_module(f'.{target}', __name__)
    globals()[name] = module  # resolve once; subsequent lookups skip this hook
    return module


def __dir__():
    return sorted(set(globals()) | set(__all__))
