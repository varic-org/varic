"""The for-each node: which nodes make up a loop's body, and running that body
once per item.

Lifted verbatim out of `run_builder.py` (2026-08-22 file-size paydown).
`LoopExec.run` reaches `_run_body` through `rb` (see rb_ns.py) so run_builder
stays the one address; `NodeSpec` is imported by value on purpose — it is
evaluated in a CLASS BODY, i.e. at import time, and `contracts` is a leaf.
"""

from integrations.database.nodes import SENTENCES as DB_SETUP_SENTENCES

from .contracts import NodeContext, NodeSpec, resolve_binding
from .rb_ns import rb
from .workflow.executor import NodeFailure
from .workflow.gate import PauseSignal
from .workflow.state import topo_sort


def _run_body(body_nodes, body_edges, registry, loop_id, item):
    """Run a loop's body subgraph once for one `item`. Mirrors the engine's
    taken-set branch routing; no persistence (the loop node summarises). Gates
    inside a loop are skipped (not paused) in v1. Returns each body node's output.

    A REFUSAL propagates (2026-09-04, parity plan B5); a bad row does not. The
    distinction is `NodeFailure.error_kind == 'agent'`, and it is not a guess about
    severity — it is where the two classes of failure actually live:

      * `kind='agent'` is raised only by the gates that say "I refuse to run": the
        wrong-vendor pin (`llm._resolve_agent_model`, `exec_classify`), the missing
        Anthropic key, a skill whose output shape the model never returned. Every one
        is about the RUN's configuration and repeats identically on all 500 rows.
        Swallowing it into {'error': '<140 chars>'} made the loop the one place in the
        product where a refusal is invisible: the node reads DONE, the run reads
        succeeded, and the only trace is a truncated string in a results array.
      * `kind='infra'` (and `'delivery'`) is what a MALFORMED ROW raises —
        `transforms._items_of` ("needs a list; it received nothing", when one item's
        upstream produced nothing) and `_op_pick` ("item {i} is a {type}", indexed per
        item). Re-raising those aborted a 500-row repeat at row 7 and threw away the
        six rows that had already succeeded.

    A database step's SETUP sentences (no connection picked, one missing/off, not a
    database, no statement) are refusals too, though they are `kind='infra'`: they read
    the step's config, so they repeat on every row.

    Re-raising every NodeFailure was the first version of this and it read as correct
    because the only test in the way raised `ValueError` — a class production never
    raises from a body node. So an ordinary exception AND a non-refusal NodeFailure
    both become that item's `error` entry; only a refusal is about the whole run.
    """
    context = {'trigger': {}, loop_id: item}  # body entry binds {{ loop_id }} -> item
    order = topo_sort(body_nodes, body_edges)
    out_edges, indeg = {}, {n['id']: 0 for n in body_nodes}
    for e in body_edges:
        out_edges.setdefault(e['source'], []).append(e)
        indeg[e['target']] = indeg.get(e['target'], 0) + 1
    taken = {nid for nid, d in indeg.items() if d == 0}  # body entry nodes
    results = {}
    for node in order:
        nid = node['id']
        if nid not in taken:
            continue
        ex = registry.get(node['type'])
        if ex is None:
            continue
        try:
            resolved = resolve_binding(node.get('config', {}), context)
            out = (
                ex.run(
                    NodeContext(
                        node_id=nid, node_type=node['type'], config=resolved, inputs=resolved
                    )
                )
                or {}
            )
        except PauseSignal:
            out = {'gate_skipped_in_loop': True}
        except NodeFailure as exc:
            if getattr(exc, 'error_kind', '') == 'agent' or str(exc) in DB_SETUP_SENTENCES:
                raise  # a refusal fails the loop node, and with it the run — visibly
            out = {'error': str(exc)[:140]}  # a malformed row is the row's problem
        except Exception as exc:
            out = {'error': str(exc)[:140]}
        context[nid] = out
        results[nid] = out
        selected = out.get('branch')
        for e in out_edges.get(nid, []):
            if e.get('branch') is None or e.get('branch') == selected:
                taken.add(e['target'])
    return results


class LoopExec:
    """For-each: iterates the loop's list input (rows) and runs the loop's downstream
    body once per item. The body's entry binds {{ loop_id }} to the current item."""

    spec = NodeSpec(type='loop')

    def __init__(self, bodies, registry):
        self.bodies = bodies  # {loop_id: (body_nodes, body_edges)}
        self.registry = registry

    def run(self, ctx):
        inp = ctx.config.get('input')
        items = inp.get('rows') if isinstance(inp, dict) and 'rows' in inp else inp
        if not isinstance(items, list):
            items = [items] if items is not None else []
        body = self.bodies.get(ctx.node_id)
        if not body or not body[0]:
            ctx.emit({'kind': 'loop', 'iterations': len(items), 'note': 'no body to iterate'})
            return {'iterations': len(items)}
        body_nodes, body_edges = body
        results = []
        for i, item in enumerate(items[:500]):  # safety cap
            results.append(
                {
                    'index': i,
                    'nodes': rb._run_body(body_nodes, body_edges, self.registry, ctx.node_id, item),
                }
            )
        ctx.emit({'kind': 'loop', 'iterations': len(results)})
        return {'iterations': len(results), 'results': results}


def _compute_loop_bodies(nodes, edges):
    """Split a translated graph into the top-level graph + each loop's body subgraph.

    A `loop` node is paired with a `loop_end` node (the loop's `cfg.end`). The body is
    everything strictly BETWEEN them — descendants(start) ∩ ancestors(end). Those body
    nodes are pulled out (the loop runs them per item); the top-level keeps a synthetic
    start→end edge so the run continues past the loop ONCE. The end node's input is
    rebound to the loop's output (its real predecessor was extracted). No end paired →
    v1 fallback: the body is all downstream descendants.
    """
    by_id = {n['id']: n for n in nodes}
    out_adj, in_adj = {}, {}
    for e in edges:
        out_adj.setdefault(e['source'], []).append(e['target'])
        in_adj.setdefault(e['target'], []).append(e['source'])

    def reach(start, adj):
        seen, stack = set(), list(adj.get(start, []))
        while stack:
            x = stack.pop()
            if x in seen:
                continue
            seen.add(x)
            stack.extend(adj.get(x, []))
        return seen

    bodies, owned, synthetic = {}, set(), []
    for n in nodes:
        if n['type'] != 'loop':
            continue
        start_id = n['id']
        end_id = (n.get('config') or {}).get('end')
        if end_id and end_id in by_id:
            body_ids = reach(start_id, out_adj) & reach(end_id, in_adj)  # strictly between
            synthetic.append({'source': start_id, 'target': end_id, 'branch': None})
            # the end's real predecessor (body exit) was extracted — bind it to the loop
            by_id[end_id].setdefault('config', {})['input'] = '{{ %s }}' % start_id
        else:
            body_ids = reach(start_id, out_adj)  # v1 fallback: all downstream
        bodies[start_id] = (
            [by_id[d] for d in body_ids if d in by_id],
            [e for e in edges if e['source'] in body_ids and e['target'] in body_ids],
        )
        owned |= body_ids
    top_nodes = [n for n in nodes if n['id'] not in owned]
    top_ids = {n['id'] for n in top_nodes}
    top_edges = [e for e in edges if e['source'] in top_ids and e['target'] in top_ids]
    top_edges += [se for se in synthetic if se['source'] in top_ids and se['target'] in top_ids]
    return top_nodes, top_edges, bodies
