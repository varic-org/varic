"""Fan-out: how one step becomes many, and how many steps become one wave.

Two independent multiplicities, both of which the executor consumes but neither of
which it needs to understand:

  - **Per-item repeat** — a step whose resolved `input` is a LIST runs once per
    element (`_run_per_item`), capped at `MAX_ITEMS_PER_STEP`.
  - **Parallel waves** — INDEPENDENT steps run at once (`_prefetch_wave`), capped
    at `MAX_PARALLEL_STEPS`, with every database write left on the caller's thread.

Split out of executor.py so `run_workflow` reads as the graph walk it is.
(KEEP IN LOCKSTEP with orchestrator/workflow_engine.py, which mirrors all of this.)
"""

import time

from agentbuilder import metrics
from agentbuilder.contracts import NodeContext, resolve_binding

from .gate import PauseSignal

# A step whose resolved `input` is a LIST runs once per item (GENERIC_AGENT_STEPS_PLAN
# primitive B). The cap is a ceiling on one step's fan-out; whatever it does NOT run is
# reported in the trace, never dropped silently — LoopExec below truncates at items[:500]
# with no note, which is the defect this deliberately does not copy.
# (KEEP IN LOCKSTEP with orchestrator/workflow_engine.MAX_ITEMS_PER_STEP.)
MAX_ITEMS_PER_STEP = 200

# Node types that never run per item, whatever they receive.
# `launch_run` is here for a subtler reason than the other three: it creates a ticket and
# then RAISES PauseSignal. Handed a list it would create a ticket for item 0, park, and
# never reach items 1..n — and on resume the node is already terminal, so they are lost
# silently. Parking is not compatible with per-item fan-out; a graph that wants one coding
# run per item needs a loop, not a repeat.
# `transform` and `condition` are here for the opposite reason to the rest: a LIST is
# exactly what they are FOR. A transform repeated per item would dedupe each item against
# itself and return the list it was given; a condition repeated per item would publish one
# `branch` per item and route on none of them (`_selected_of` reads a repeated step's
# outputs as no selection at all). Both would look like they worked.
_NEVER_REPEAT = frozenset({'loop', 'loop_end', 'gate', 'launch_run', 'transform', 'condition'})

# How many INDEPENDENT steps may run at once. A graph draws a fan-out — three lenses off
# one grouping step — and the engine used to walk it one node at a time, so the drawing was
# parallel and the run was not. The cap exists because parallel steps multiply PEAK spend
# and burst straight into provider rate limits.
# (KEEP IN LOCKSTEP with orchestrator/workflow_engine.MAX_PARALLEL_STEPS.)
MAX_PARALLEL_STEPS = 4

# Steps that must never run beside another. `gate`, `launch_run` and `await_tickets` raise
# PauseSignal to PARK the run — parking is a property of the whole run, not of one branch,
# so a step that can park is run alone and in order. Loops carry their own body semantics
# here and are left out for the same reason.
#
# `await_tickets` was missing until 2026-08-26, and the omission is the same drift that hit
# `api_workflow_trigger`'s approve guard: `launch_run` was named by literal, a SECOND node
# that parks the same way arrived, and every list of "the parking node" silently kept
# meaning one of them. Beside a wave sibling its PauseSignal aborts the wave, so the
# sibling's completed work is discarded and re-executed. `test_workflow_parallel` pins the
# set against `exec_launch.MACHINE_PARKED_NODE_TYPES` so a third one cannot drift again.
_NEVER_PARALLEL = frozenset({'gate', 'launch_run', 'await_tickets', 'loop', 'loop_end'})


def _prefetch_wave(wave, node_registry, run, configs, flusher=None):
    """Run several INDEPENDENT steps at once; return {node_id: result} / {node_id: exc}.

    Only `executor.run` happens off the main thread. Every database write — the NodeRun
    rows, the run status, the routing — stays on the caller's thread and in graph order, so
    the persistence path is byte-identical to a serial run and only the waiting overlaps.
    The one exception is the caller's `flusher(node_id)`: the throttled trace write a live
    step makes from its own thread so the dock can tail it (a trace-only UPDATE by id;
    the node-end save on the main thread still writes the whole row).

    `close_old_connections()` on both ends of a worker is not optional: Django opens a
    connection PER THREAD and hands it back to nobody, so a pool thread would accumulate
    one per wave and eventually exhaust the database's connection limit.
    (KEEP IN LOCKSTEP with orchestrator/workflow_engine._prefetch_wave. Its only intended
    difference is that SQLite needs an explicit per-worker connection, where the ORM does
    this for itself.)
    """
    import concurrent.futures as _cf

    from django.db import close_old_connections

    results, errors = {}, {}

    def _one(node_id, node_type, resolved):
        _t0 = time.monotonic()
        close_old_connections()
        try:
            executor = node_registry.get(node_type)
            ctx = NodeContext(
                node_id=node_id,
                node_type=node_type,
                config=resolved,
                inputs=resolved,
                run=run,
                _flush=flusher(node_id) if flusher is not None else None,
            )
            items = resolved.get('input')
            mode = str(resolved.get('run_mode') or '').strip().lower()
            if isinstance(items, list) and mode != 'all' and node_type not in _NEVER_REPEAT:
                out, failures = _run_per_item(executor, ctx, items)
            else:
                with metrics.capturing(ctx):
                    out, failures = executor.run(ctx), 0
            return out, failures, ctx.trace, time.monotonic() - _t0
        except Exception as exc:
            # The trace rides the exception. A worker that failed after two model passes
            # used to hand back nothing but the error, so its row said "no model call"
            # and the run's bill left out exactly the step that cost the most.
            exc.workflow_trace = list(ctx.trace) if 'ctx' in locals() else []
            raise
        finally:
            close_old_connections()

    with _cf.ThreadPoolExecutor(max_workers=min(len(wave), MAX_PARALLEL_STEPS)) as pool:
        futures = {pool.submit(_one, n['id'], n['type'], configs[n['id']]): n['id'] for n in wave}
        for fut in _cf.as_completed(futures):
            nid = futures[fut]
            try:
                results[nid] = fut.result()
            except Exception as exc:  # noqa: BLE001 — re-raised on the main thread, in order
                errors[nid] = exc
    return results, errors


def _run_per_item(executor, ctx, items):
    """Run `executor` once per element of `items`; return (results, failures).

    Cardinality is preserved: a failing item CARRIES THE ERROR IN PLACE rather than
    failing the node (which would discard every good result) or being dropped (silent
    truncation is the one unacceptable outcome). Trace events from every item land on the
    shared trace list, so the run panel shows the whole step. A PauseSignal propagates — a
    gate inside a repeated step parks the run rather than being swallowed.

    (KEEP IN LOCKSTEP with orchestrator/workflow_engine._run_per_item. The only intended
    difference is `connection`, which exists on this plane's NodeContext and not on the
    other's — dropping it would silently strip a node's credential handle on every
    repeated run.)
    """
    # `merge_into_item`: the step's result is laid OVER the item it ran on, rather than
    # replacing it. A verifier returns a verdict and a corrected severity; without this the
    # item it was judging — its file, its line, its evidence — is gone by the next step.
    merge = str(ctx.config.get('merge_into_item') or '').strip().lower() in ('1', 'true', 'yes')
    run_items, extra = items[:MAX_ITEMS_PER_STEP], len(items) - MAX_ITEMS_PER_STEP
    if extra > 0:
        ctx.emit(
            {
                'kind': 'repeat_capped',
                'ran': len(run_items),
                'not_run': extra,
                'cap': MAX_ITEMS_PER_STEP,
                'note': f'{extra} item(s) past the per-step cap were NOT run',
            }
        )
    results, failures = [], 0
    for i, item in enumerate(run_items):
        sub = NodeContext(
            node_id=ctx.node_id,
            node_type=ctx.node_type,
            config={**ctx.config, 'input': item, 'item_index': i},
            inputs={**ctx.inputs, 'input': item, 'item_index': i},
            connection=ctx.connection,
            run=ctx.run,
            _trace=ctx._trace,
            _started=ctx._started,  # `t` is the STEP's clock, not the item's
            _flush=ctx._flush,
        )
        try:
            with metrics.capturing(sub):
                got = executor.run(sub) or {}
            if merge and isinstance(item, dict) and isinstance(got, dict):
                # The item first, the result over it: a step may correct a field it was
                # given (a verifier downgrading `severity`, fixing a drifted `line`).
                got = {**item, **got}
            results.append(got)
        except PauseSignal:
            raise
        except Exception as exc:
            failures += 1
            kind = getattr(exc, 'error_kind', '') or 'infra'
            failed = {
                'error': {'kind': kind, 'message': str(exc), 'node': ctx.node_id},
                'item_index': i,
            }
            # Even a failed item keeps what it was given when merging — losing the item
            # because judging it failed is the silent drop this refuses.
            results.append({**item, **failed} if (merge and isinstance(item, dict)) else failed)
    return results, failures


def wave_from(order, idx, *, taken, skipped_ids, done_ids, prefetched, in_nodes, settled):
    """The steps runnable RIGHT NOW. A step qualifies only if every predecessor has
    already settled, so members of a wave cannot depend on each other — the dependency
    rule is unchanged, it is simply applied to a set instead of to one node."""
    out = []
    for n in order[idx:]:
        nid = n['id']
        if nid in skipped_ids or nid in done_ids or nid in prefetched:
            continue
        if nid not in taken or n['type'] in _NEVER_PARALLEL:
            continue
        if not all(settled(p) for p in (in_nodes.get(nid) or [])):
            continue
        out.append(n)
        if len(out) >= MAX_PARALLEL_STEPS:
            break
    return out


def resolve_wave_configs(wave, context, in_nodes):
    """Resolve every wave member's bindings up front, against a context that cannot
    change while they run — that is what makes the wave safe. Returns
    {node_id: resolved_config}, or None if any binding raised: reporting a binding
    error, with its own message and its own routing, is the serial path's job."""
    cfgs = {}
    for n in wave:
        try:
            rc = resolve_binding(n.get('config', {}), context)
            preds = in_nodes.get(n['id']) or []
            if len(preds) > 1 and 'input' not in (n.get('config') or {}):
                rc = {**rc, 'input': {x: context[x] for x in preds if x in context}}
            cfgs[n['id']] = rc
        except Exception:  # noqa: BLE001 — a binding error is the serial path's job to
            return None  # report, with its own message and routing
    return cfgs
