"""The setup engine: ONE implementation, two machines.

`Conversation(..., machine=None)` runs the commands directly on the machine it is
called from; `machine=CageMachine(...)` puts each command inside a container. The agent,
the classifier, the prompt, the runbook and the verdict are byte-identical either way --
that is the whole reason this is a package and not two copies.

D4, and it is binding: **the desktop keeps the native path.** A laptop setting up its own
local project must not need Docker installed, so nothing here may make a container runtime
a precondition of importing or running the engine. The box always containerises; the
laptop never does.

It lives outside `orchestrator/` because it has two callers now — the desktop
(`orchestrator/web_setup.py`) and the worker box (`host_agent/`) — and `services/runner/`
and `services/orchestrator/` may not import each other. It lives outside `setup_core/`
because `llm.py` imports `llm_core`, which `setup_core/tests/test_oneway.py` forbids by
AST walk: `setup_core` is a stdlib leaf and stays one.
"""
