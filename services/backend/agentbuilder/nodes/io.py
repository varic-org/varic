"""I/O + control node impls (Level 1 — WS-B B9 + WS-A A3 gate).

Generic wrappers over the connector SDK (Seam 3) and the human-gate primitive.
None of these know about a specific integration — they read `integration` +
`capability` from their config and call the host-provided ConnectorHandler. The
one exception, ProposeCommentsNode, is the PR-review-specific bridge that turns
review findings into post_comment proposals (a B-stream node impl); it's how the
generic gate stays dumb while the domain logic lives in a node.
"""

from typing import Any

from agentbuilder.contracts import NodeContext, NodeSpec, Port
from agentbuilder.integrations.registry import REGISTRY
from agentbuilder.workflow.gate import PauseSignal


class TriggerNode:
    """Graph entry point: re-emits its (resolved) config as outputs, so a graph
    can name the trigger payload's fields for downstream nodes to bind to —
    e.g. config {"repo": "{{ trigger.repo }}"} → output {"repo": ...}."""

    spec = NodeSpec(type='trigger')

    def run(self, ctx: NodeContext) -> dict[str, Any]:
        return dict(ctx.config)


class ReadNode:
    """Read one document/value from a connector source (Seam 3 read_source)."""

    spec = NodeSpec(type='read', outputs=(Port('value'),))

    def __init__(self, connectors=None):
        self.connectors = connectors

    def run(self, ctx: NodeContext) -> dict[str, Any]:
        handler = _handler(self.connectors, ctx.config['integration'])
        value = handler.read_source(
            ctx.config['capability'], ctx.config.get('params', {}), ctx.connection
        )
        return {'value': value}


class QueryNode:
    """Run a collection query against a connector (Seam 3 run_query) — the rows a
    downstream for-each fans out over (loop node is a later WS-A ticket)."""

    spec = NodeSpec(type='query', outputs=(Port('rows'),))

    def __init__(self, connectors=None):
        self.connectors = connectors

    def run(self, ctx: NodeContext) -> dict[str, Any]:
        handler = _handler(self.connectors, ctx.config['integration'])
        rows = handler.run_query(
            ctx.config['capability'], ctx.config.get('params', {}), ctx.connection
        )
        return {'rows': list(rows)}


class ProposeCommentsNode:
    """Turn review findings into post_comment proposals (mirrors the M3
    engine._create_proposals). Output `proposals` is the generic proposed-action
    shape the gate pauses on. PR-review-specific glue; other domains get their own
    propose-builder node."""

    spec = NodeSpec(type='propose_comments', outputs=(Port('proposals'),))

    def run(self, ctx: NodeContext) -> dict[str, Any]:
        integration = ctx.config.get('integration', 'github')
        capability = ctx.config.get('capability', 'post_comment')
        repo = ctx.config['repo']
        number = ctx.config['number']
        findings = ctx.config.get('findings', []) or []
        action = REGISTRY.resolve_action(integration, capability)  # tier + blast radius

        proposals = []
        for finding in findings:
            body = finding.get('body', '')
            path, line = finding.get('path'), finding.get('line')
            if path and line:
                body = f'`{path}:{line}` — {body}'
            proposals.append(
                {
                    'integration': integration,
                    'capability': capability,
                    'params': {'repo': repo, 'number': number, 'body': body},
                    'blast_radius': action.blast_radius.value,
                    'summary': body[:120],
                }
            )
        return {'proposals': proposals}


class ProposeResetsNode:
    """Turn queried stuck-job rows into reset_row proposals — one per row (mirrors
    ProposeCommentsNode). Empty rows → no proposals → the gate finds nothing and
    the run finishes. The DB-triage analogue of the PR-review propose builder;
    until a generic per-item (for-each) proposer lands, each domain maps its
    collection to its action with a small node like this."""

    spec = NodeSpec(type='propose_resets', inputs=(Port('rows'),), outputs=(Port('proposals'),))

    def run(self, ctx: NodeContext) -> dict[str, Any]:
        integration = ctx.config.get('integration', 'database')
        capability = ctx.config.get('capability', 'reset_row')
        rows = ctx.config.get('rows', []) or []
        action = REGISTRY.resolve_action(integration, capability)
        return {
            'proposals': [
                {
                    'integration': integration,
                    'capability': capability,
                    'params': {'row_id': row['id']},
                    'blast_radius': action.blast_radius.value,
                    'summary': f'reset job {row["id"]}',
                }
                for row in rows
            ]
        }


class ProposeNode:
    """Generic single-action proposer: emit one proposed action for any connector
    capability, stamped with the registry's blast radius. Where ProposeCommentsNode
    is the PR-review-specific fan-out (findings → many comments), this is the
    connector-agnostic form — config names the integration/capability/params and
    out comes one proposal for the gate."""

    spec = NodeSpec(type='propose', outputs=(Port('proposals'),))

    def run(self, ctx: NodeContext) -> dict[str, Any]:
        integration = ctx.config['integration']
        capability = ctx.config['capability']
        action = REGISTRY.resolve_action(integration, capability)  # tier + blast radius
        return {
            'proposals': [
                {
                    'integration': integration,
                    'capability': capability,
                    'params': ctx.config.get('params', {}),
                    'blast_radius': action.blast_radius.value,
                    'summary': ctx.config.get('summary', f'{integration}:{capability}'),
                }
            ]
        }


class BranchNode:
    """Conditional router (WS-A A2). Surfaces a bound value as the `branch`
    selector the executor routes on — only outgoing edges whose label equals this
    value (or have no label) are followed; unreached nodes are SKIPPED. The
    decision itself is made upstream (e.g. an llm/classify node); this node just
    exposes it as the routing key, keeping the executor free of node-type logic."""

    spec = NodeSpec(type='branch', inputs=(Port('value'),), outputs=(Port('branch'),))

    def run(self, ctx: NodeContext) -> dict[str, Any]:
        value = ctx.config.get('value')
        return {'branch': value}


class GateNode:
    """Human approval gate: pause the run pending a decision on `proposals`. If
    there are no proposals, there's nothing to approve — the run continues (and,
    with nothing downstream, finishes), faithfully mirroring 'review found
    nothing → DONE'."""

    spec = NodeSpec(type='gate', inputs=(Port('proposals'),), outputs=(Port('proposals'),))

    def run(self, ctx: NodeContext) -> dict[str, Any]:
        proposals = ctx.config.get('proposals', []) or []
        if not proposals:
            return {'proposals': []}
        raise PauseSignal(proposals)


def _handler(connectors, integration_id: str):
    if connectors is None:
        raise RuntimeError(f'node needs a connector for {integration_id!r} but none was provided')
    return connectors(integration_id)
