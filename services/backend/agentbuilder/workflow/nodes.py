"""Stub node types for the Block-3 conformance proof.

Two trivial NodeExecutors — just enough to prove the engine runs a graph and
flows one node's output into another's config via {{ ref }} binding. The real
node library (trigger / read / query / llm / agent / git / action / control /
gate / evaluator) is Level-1; it implements the same NodeExecutor protocol these
do, so the engine never changes to accommodate it.
"""

from typing import Any

from agentbuilder.contracts import NodeContext, NodeSpec, Port


class ConstantNode:
    """Emits a fixed value from its config — a graph source for tests/seeds."""

    spec = NodeSpec(type='constant', outputs=(Port('value'),))

    def run(self, ctx: NodeContext) -> dict[str, Any]:
        return {'value': ctx.config.get('value')}


class EchoNode:
    """Returns its `text` config unchanged — used to prove a {{ ref }} binding
    carries an upstream node's output through to a downstream node."""

    spec = NodeSpec(type='echo', inputs=(Port('text'),), outputs=(Port('text'),))

    def run(self, ctx: NodeContext) -> dict[str, Any]:
        ctx.emit({'kind': 'echo', 'text': ctx.config.get('text')})
        return {'text': ctx.config.get('text')}


# A node registry maps a node `type` to its executor instance. The engine takes
# one of these so node types are pluggable (Level-1 registers the real library).
STUB_NODES: dict[str, Any] = {
    'constant': ConstantNode(),
    'echo': EchoNode(),
}
