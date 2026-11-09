"""Node library (Level 1 — WS-B B8/B9 + the generic gate).

The real node TYPES that plug into the generic executor. Each implements the
frozen `NodeExecutor` protocol (Seam 2) — a `spec` + `run(ctx) -> outputs` — so
the engine runs them without knowing what they do. `build_node_registry` wires
the type→executor map the executor takes, injecting the two host-bound
dependencies a node can't own itself:

  - `connectors(integration_id) -> ConnectorHandler` — how read/query/action
    nodes reach an external system (creds stay on the host, never in the graph).
  - `reviewer` — the injectable model seam (review.py) the LLM/review node calls.

Tests pass stubs for both; production wires real connectors + a ClaudeReviewer.
"""

from .io import (
    BranchNode,
    GateNode,
    ProposeCommentsNode,
    ProposeNode,
    ProposeResetsNode,
    QueryNode,
    ReadNode,
    TriggerNode,
)
from .llm import ReviewNode


def build_node_registry(*, connectors=None, reviewer=None) -> dict:
    """Return the node `type` -> NodeExecutor instance map for the executor."""
    return {
        'trigger': TriggerNode(),
        'read': ReadNode(connectors),
        'query': QueryNode(connectors),
        'review': ReviewNode(reviewer),
        'propose_comments': ProposeCommentsNode(),
        'propose_resets': ProposeResetsNode(),
        'propose': ProposeNode(),
        'branch': BranchNode(),
        'gate': GateNode(),
    }


def connector_provider(handlers: dict):
    """Build a `connectors` provider from an `{integration_id: handler}` dict."""

    def provide(integration_id: str):
        try:
            return handlers[integration_id]
        except KeyError:
            raise KeyError(f'no connector handler for integration {integration_id!r}') from None

    return provide


__all__ = [
    'build_node_registry',
    'connector_provider',
    'TriggerNode',
    'ReadNode',
    'QueryNode',
    'ReviewNode',
    'ProposeCommentsNode',
    'ProposeResetsNode',
    'ProposeNode',
    'BranchNode',
    'GateNode',
]
