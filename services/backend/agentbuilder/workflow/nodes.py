"""Stub node types the engine's own tests run: trivial NodeExecutors, just enough to prove
the engine runs a graph, flows one node's output into another's config via {{ ref }}
binding, routes on a branch and parks at a gate. The builder's node library
(`run_builder._registry`) implements the same NodeExecutor protocol.
"""

from typing import Any

from agentbuilder.contracts import NodeContext, NodeSpec, Port

from .gate import PauseSignal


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


class TriggerNode:
    """Graph entry point: re-emits its resolved config as outputs."""

    spec = NodeSpec(type='trigger')

    def run(self, ctx: NodeContext) -> dict[str, Any]:
        return dict(ctx.config)


class BranchNode:
    """Publishes its `value` config as the `branch` the engine routes on."""

    spec = NodeSpec(type='branch', inputs=(Port('value'),), outputs=(Port('branch'),))

    def run(self, ctx: NodeContext) -> dict[str, Any]:
        return {'branch': ctx.config.get('value')}


class GateNode:
    """Parks the run on its `proposals` config; with none, passes through."""

    spec = NodeSpec(type='gate', inputs=(Port('proposals'),), outputs=(Port('proposals'),))

    def run(self, ctx: NodeContext) -> dict[str, Any]:
        proposals = ctx.config.get('proposals', []) or []
        if not proposals:
            return {'proposals': []}
        raise PauseSignal(proposals)


# A node registry maps a node `type` to its executor instance. The engine takes
# one of these so node types are pluggable.
STUB_NODES: dict[str, Any] = {
    'constant': ConstantNode(),
    'echo': EchoNode(),
    'trigger': TriggerNode(),
    'branch': BranchNode(),
    'gate': GateNode(),
}
