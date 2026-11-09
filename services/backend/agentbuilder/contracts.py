"""Node interface (Level 0 — Seam 2).

The one idea that keeps the *executor* generic: the engine knows nothing about
what a node does. Every node type — trigger, read, query, llm, agent, git,
action, control, gate, evaluator — implements the same tiny `NodeExecutor`
protocol (a `spec` describing its ports + a `run(ctx)` that returns a dict of
outputs). The engine topo-sorts the graph, resolves each node's config bindings,
hands it a `NodeContext`, and stores whatever dict it returns. Adding a node type
= one NodeExecutor, with zero change to the engine, persistence, or the gate.

This module also owns the **`{{ ref }}` binding evaluator** — how a node's config
references upstream outputs. A node never reaches into the run; it declares
`{"text": "{{ trigger.pr }}"}` and the engine resolves the ref against the run
context before calling `run`. Refs are dotted paths rooted at a node id (or the
special `trigger`): `{{ trigger.pr.number }}`, `{{ n2.verdict }}`.

Resolution rules (deliberate, tested):
- A value that is *exactly* one ref (`"{{ n2.verdict }}"`) returns the referenced
  value with its TYPE PRESERVED (a dict stays a dict, a list stays a list).
- A ref EMBEDDED in surrounding text (`"PR {{ trigger.pr.number }} failed"`) does
  string substitution — every ref is stringified and spliced in.
- dict/list config is resolved recursively; non-string leaves pass through.

Plain frozen dataclasses + a Protocol, no Django, so the contract stays portable
and cheap to unit-test. The connector SDK (Seam 3) and the engine (Block 3) both
depend on this module; nothing here depends on them.
"""

import re
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

# ---------------------------------------------------------------------------
# Node shape
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Port:
    """One named input or output of a node. `schema` is advisory in v1 ('any');
    it exists so the builder can later validate that an edge connects compatible
    ports without a contract change."""

    name: str
    schema: str = 'any'


@dataclass(frozen=True)
class NodeSpec:
    """What a node TYPE declares: its inputs, its outputs, and the JSON-schema-ish
    shape of its static config. The builder reads these to render a node's
    config form and to validate edges; the engine reads `inputs` to know which
    config keys to resolve as bindings."""

    type: str
    inputs: tuple[Port, ...] = ()
    outputs: tuple[Port, ...] = ()
    config_schema: Mapping[str, Any] = field(default_factory=dict)


@dataclass
class NodeContext:
    """Everything a node needs to run one step, handed to it by the engine.

    - `config` is the node's resolved config (bindings already evaluated).
    - `inputs` is the resolved input map (same data, the binding-derived subset).
    - `connection` is the host-bound credential handle for the node's integration
      (None for pure/compute nodes); the node calls the connector through it and
      never sees raw secrets beyond what the host injects.
    - `run` is an opaque handle to the WorkflowRun (id, project, owner) for
      persistence/telemetry — kept loose so this module stays Django-free.
    - `emit` appends a trace event (tool call, model turn) to the NodeRun trace,
      stamped `t` (seconds since the step started — the dock's time column) unless
      the event already carries one, and hands the whole trace to `_flush` so the
      executor can persist a LIVE step's trace as it grows.
    """

    node_id: str
    node_type: str
    config: dict[str, Any]
    inputs: dict[str, Any]
    connection: Any = None
    run: Any = None
    _trace: list = field(default_factory=list)
    _started: float = field(default_factory=time.monotonic)
    _flush: Any = None

    def emit(self, event: Mapping[str, Any]) -> None:
        stamped = dict(event)
        stamped.setdefault('t', round(time.monotonic() - self._started, 1))
        self._trace.append(stamped)
        if self._flush is not None:
            self._flush(self._trace)

    @property
    def trace(self) -> list:
        return list(self._trace)


def throttled(write, window: float, clock=time.monotonic):
    """A flush that calls `write(trace)` at most once per `window` seconds — the first
    call always goes through, a call inside the window is dropped (the next emit, or the
    node-end save, carries its events). In-line on emit: no timer, no thread.
    (KEEP IN LOCKSTEP with orchestrator/workflow_contracts.throttled.)"""
    last = None

    def flush(trace):
        nonlocal last
        now = clock()
        if last is not None and now - last < window:
            return
        last = now
        write(list(trace))

    return flush


@runtime_checkable
class NodeExecutor(Protocol):
    """The single interface every node type implements. `spec` is a class-level
    declaration; `run` does the work and returns this node's outputs as a dict
    (the data downstream nodes bind to via {{ node_id.field }})."""

    spec: NodeSpec

    def run(self, ctx: NodeContext) -> dict[str, Any]: ...


# ---------------------------------------------------------------------------
# {{ ref }} binding evaluator
# ---------------------------------------------------------------------------


class BindingError(ValueError):
    """Raised when a {{ ref }} cannot be resolved against the run context —
    unknown root node, missing field, or indexing into a non-collection."""


# A binding token: {{ dotted.path }}. Whitespace around the path is tolerated.
_REF = re.compile(r'\{\{\s*([^}]+?)\s*\}\}')


def resolve_field_path(path: str, context: Mapping[str, Any]) -> Any:
    """Walk a dotted path (`trigger.pr.number`, `n2.verdict`) into the run
    context. The first segment is a root key (a node id or 'trigger'); the rest
    index into the value via mapping keys or list indices. Raises BindingError on
    any miss so a broken graph fails loudly rather than silently binding None."""
    segments = path.split('.')
    root = segments[0]
    if root not in context:
        raise BindingError(f'unknown binding root {root!r} (path {path!r})')
    value: Any = context[root]
    for seg in segments[1:]:
        if isinstance(value, Mapping):
            if seg not in value:
                raise BindingError(f'no field {seg!r} in {path!r}')
            value = value[seg]
        elif isinstance(value, (list, tuple)):
            try:
                value = value[int(seg)]
            except (ValueError, IndexError):
                raise BindingError(f'bad list index {seg!r} in {path!r}') from None
        else:
            raise BindingError(f'cannot index {seg!r} into {type(value).__name__} at {path!r}')
    return value


def resolve_binding(value: Any, context: Mapping[str, Any]) -> Any:
    """Recursively resolve {{ ref }} bindings in a config value.

    - whole-string single ref → referenced value, TYPE PRESERVED
    - ref(s) embedded in text → string substitution (each ref stringified)
    - dict / list → resolved element-wise
    - anything else → returned unchanged
    """
    if isinstance(value, str):
        return _resolve_str(value, context)
    if isinstance(value, Mapping):
        return {k: resolve_binding(v, context) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve_binding(v, context) for v in value]
    return value


def _resolve_str(text: str, context: Mapping[str, Any]) -> Any:
    matches = list(_REF.finditer(text))
    if not matches:
        return text
    # Exactly one ref spanning the whole string → preserve the referenced type.
    if len(matches) == 1 and matches[0].span() == (0, len(text)):
        return resolve_field_path(matches[0].group(1), context)
    # Otherwise splice each ref's stringified value into the surrounding text.
    return _REF.sub(lambda m: str(resolve_field_path(m.group(1), context)), text)
