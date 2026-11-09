"""Run state + graph ordering for the generic executor (Block 3).

`topo_sort` linearizes the DAG (Kahn's algorithm) so every node runs after the
nodes it binds to. v1 is sequential: it executes one valid topological order.
Control-flow node types (branch, for-each, parallel) are Level-1 — they'll drive
ordering dynamically; this is the straight-line spine they extend.

The run context is just a dict: `{'trigger': <payload>, '<node_id>': <outputs>}`.
Every {{ ref }} a node declares resolves against it (see contracts.resolve_binding).
"""

from collections.abc import Mapping
from typing import Any


class CycleError(ValueError):
    """Raised when the graph has a cycle (no valid execution order). v1 graphs are
    DAGs; loops are expressed by an explicit for-each node, not a back-edge."""


def topo_sort(
    nodes: list[Mapping[str, Any]], edges: list[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Return the nodes in a valid execution order (dependencies first).

    `nodes` are dicts with at least an `id`; `edges` are dicts with `source` and
    `target`. Raises CycleError if no ordering exists, or KeyError-free ValueError
    if an edge names an unknown node.
    """
    by_id: dict[str, dict[str, Any]] = {}
    for n in nodes:
        nid = n['id']
        if nid in by_id:
            raise ValueError(f'duplicate node id {nid!r}')
        by_id[nid] = dict(n)

    indegree: dict[str, int] = dict.fromkeys(by_id, 0)
    adjacency: dict[str, list[str]] = {nid: [] for nid in by_id}
    for e in edges:
        src, tgt = e['source'], e['target']
        if src not in by_id or tgt not in by_id:
            raise ValueError(f'edge {src!r}->{tgt!r} references an unknown node')
        adjacency[src].append(tgt)
        indegree[tgt] += 1

    # Seed with roots in declared order — stable, predictable ordering.
    ready = [nid for nid in by_id if indegree[nid] == 0]
    order: list[dict[str, Any]] = []
    while ready:
        nid = ready.pop(0)
        order.append(by_id[nid])
        for nxt in adjacency[nid]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                ready.append(nxt)

    if len(order) != len(by_id):
        raise CycleError('workflow graph has a cycle')
    return order


def adjacency(nodes, edges):
    """The graph indexed the four ways run_workflow walks it: a node's outgoing edges
    (routing), its incoming edges (why it was skipped), its DISTINCT predecessors
    (fan-in), and the root ids — indegree 0, where the `taken` set starts."""
    out_edges: dict = {n['id']: [] for n in nodes}
    in_edges: dict = {n['id']: [] for n in nodes}
    in_nodes: dict = {n['id']: [] for n in nodes}
    indegree = {n['id']: 0 for n in nodes}
    for e in edges:
        indegree[e['target']] += 1
        out_edges[e['source']].append(e)
        in_edges[e['target']].append(e)
        if e['source'] not in in_nodes[e['target']]:
            in_nodes[e['target']].append(e['source'])
    return out_edges, in_edges, in_nodes, {nid for nid, d in indegree.items() if d == 0}
