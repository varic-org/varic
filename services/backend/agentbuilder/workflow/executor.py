"""Generic workflow executor (Level 0 Block 3 + Level 1 WS-A A1/A3).

`run_workflow` runs ANY graph of NodeExecutors with zero per-node-type knowledge:

  1. create a WorkflowRun (RUNNING) snapshotting the spec,
  2. topo-sort the nodes,
  3. per node: resolve its config bindings against the run context, run its
     NodeExecutor, persist a NodeRun, publish outputs into the context,
  4. mark the run DONE — or FAILED (recorded on NodeRun + run) on any error.
     A node with `on_failure: 'continue'` in its config instead records the
     failure and routes ONLY its 'failure'-labeled edges; the run then finishes
     HANDLED instead of DONE. ('failure' and '✓' are reserved edge labels.)

Every capability — agents, git, actions, gates, loops — is just a node TYPE
behind the same protocol; this function does not special-case any of them.

Level 1 adds two things, both leaning on the durable NodeRun (Seam 1):

  - **Gate / pause.** A gate node raises `PauseSignal`; the executor stores its
    proposed actions on the NodeRun (status AWAITING_APPROVAL) and parks the run
    at AWAITING_APPROVAL. Nothing downstream runs.
  - **Resume.** `run_workflow(resume=run, ...)` rebuilds the context from the
    run's already-DONE NodeRuns and skips them, continuing from where it paused —
    no upstream node re-executes. `approve_gate` executes the human-approved
    actions on a paused gate, then resumes.

Bindings are resolved here, not in the node, so a node stays a pure function of
its resolved inputs.
"""

import time
from collections.abc import Mapping
from typing import Any

from django.utils import timezone

from agentbuilder import metrics
from agentbuilder.contracts import NodeContext, resolve_binding, throttled
from agentbuilder.models import NodeRun, WorkflowRun, WorkflowRunCallback

from .gate import PauseSignal, approve_gate  # noqa: F401  (re-exported: graphs, run_builder)
from .resume import open_run
from .routing import (  # noqa: F401  (re-exported: run_builder imports RESERVED_EDGE_LABELS)
    RESERVED_EDGE_LABELS,
    _edge_follows,
    _selected_of,
    _skip_reason,
)
from .state import adjacency, topo_sort
from .waves import (  # noqa: F401  (re-exported: test_workflow_parallel imports MAX_PARALLEL_STEPS)
    _NEVER_PARALLEL,
    _NEVER_REPEAT,
    MAX_ITEMS_PER_STEP,
    MAX_PARALLEL_STEPS,
    _prefetch_wave,
    _run_per_item,
    resolve_wave_configs,
    wave_from,
)

#: A live step's trace reaches its row at most this often (the run panel polls every 5 s).
TRACE_FLUSH_SECONDS = 2.0


def _trace_flusher(node_run):
    """The throttled mid-step write: `trace` only, by id — safe from a wave worker's
    thread, and the node-end save still writes the whole row. (KEEP IN LOCKSTEP with
    orchestrator/workflow_executor._trace_flusher.)"""
    return throttled(
        lambda trace: NodeRun.objects.filter(id=node_run.id).update(trace=trace),
        TRACE_FLUSH_SECONDS,
    )


class NodeFailure(RuntimeError):
    """A node failure that carries an error-taxonomy kind ('infra' | 'agent' |
    'delivery' — the same vocabulary tasks._failure_of uses) so the run panel can
    render its badge + remedy line. The executor persists the kind as structured
    outputs {'error': {'kind', 'message', ...}} on the failed NodeRun; plain
    exceptions keep today's behavior (string error only, no badge)."""

    def __init__(self, message, kind='infra'):
        super().__init__(message)
        self.error_kind = kind


def _cancel_requested(run: WorkflowRun) -> bool:
    """The cancel endpoint flips the run's status from another request/worker —
    always RE-READ from the DB, never trust the in-memory instance."""
    return (
        WorkflowRun.objects.filter(id=run.id).values_list('status', flat=True).first()
    ) == WorkflowRun.Status.CANCELLED


def _finish_cancelled(run: WorkflowRun) -> WorkflowRun:
    """Cooperative stop at a node boundary: create a SKIPPED NodeRun for every
    spec node that has no NodeRun yet, then finalize the run as CANCELLED
    (terminal + honest, R12 — never presents as succeeded). completed_at is kept
    if the cancel endpoint already stamped it."""
    spec = run.spec or {}
    existing = set(run.node_runs.values_list('node_id', flat=True))
    for n in spec.get('nodes', []):
        if n['id'] not in existing:
            NodeRun.objects.create(
                run=run,
                node_id=n['id'],
                node_type=n['type'],
                status=NodeRun.Status.SKIPPED,
                completed_at=timezone.now(),
            )
    run.status = WorkflowRun.Status.CANCELLED
    if run.completed_at is None:
        run.completed_at = timezone.now()
    run.save(update_fields=['status', 'completed_at'])
    return run


def run_workflow(
    *,
    node_registry: Mapping[str, Any],
    owner=None,
    project=None,
    nodes: list[Mapping[str, Any]] | None = None,
    edges: list[Mapping[str, Any]] | None = None,
    trigger_payload: Mapping[str, Any] | None = None,
    definition=None,
    resume: WorkflowRun | None = None,
    parallel: bool = False,
) -> WorkflowRun:
    """Execute (or resume) a workflow graph and return the WorkflowRun.

    `parallel` runs INDEPENDENT steps at once. Opt-in, and off by default, for a reason
    worth writing down: Django's `TestCase` wraps each test in a transaction that a WORKER
    THREAD'S connection cannot see. A step reading its own rows from a wave inside such a
    test would find an EMPTY database — and an agent step that finds no skill does not
    fail, it runs unshaped. It would pass, wrongly. Production data is committed and has
    no such problem; a test that wants a wave needs `TransactionTestCase`.

    Fresh run: pass owner/project/nodes/edges (+ optional trigger_payload). Resume:
    pass `resume=<a paused WorkflowRun>` and the same node_registry; nodes/edges
    are read back from the run's spec snapshot. `node_registry` maps a node `type`
    to a NodeExecutor instance — the engine's only knowledge of node behavior.
    """
    run, nodes, edges, context = open_run(
        resume=resume,
        owner=owner,
        project=project,
        definition=definition,
        nodes=nodes,
        edges=edges,
        trigger_payload=trigger_payload,
    )
    if nodes is None:
        return run  # a resume that lost to a cancel — nothing ran, the run is refreshed

    # 'trigger' is the reserved binding root for the trigger payload — a node may
    # not take that id, or its outputs would clobber the payload in the context.
    if any(n['id'] == 'trigger' for n in nodes):
        return _fail_run(run, "node id 'trigger' is reserved (it is the payload binding root)")

    try:
        order = topo_sort(nodes, edges)
    except Exception as exc:  # cycle / bad edge — fail before any node runs
        return _fail_run(run, f'invalid graph: {exc}')

    done_ids = set(context) - {'trigger'}
    # Nodes SKIPPED in a prior segment stay skipped: they must not replay edges on resume
    # (their outputs are a `not_reached` MARKER, not a result — `_skip_reason` reads it back
    # as "did not run") and must not be re-processed into duplicate NodeRun rows.
    skipped_ids = (
        set(run.node_runs.filter(status=NodeRun.Status.SKIPPED).values_list('node_id', flat=True))
        if resume is not None
        else set()
    )
    done_ids -= skipped_ids

    # Conditional routing (WS-A A2): a node is executed only if it is *taken* —
    # reachable from a root via followed edges. Roots (indegree 0) and already-done
    # nodes are taken; each executed node then marks its followed edges' targets
    # taken. An edge is followed when it has no `branch` label, or its label equals
    # the node's `branch` output. Straight-line graphs (no labels) take every node,
    # so behavior is identical to before.
    out_edges, in_edges, in_nodes, roots = adjacency(nodes, edges)
    taken = roots | done_ids
    # node_id -> why it was not reached, so a skip caused by a skip stays attributable
    # to the node that actually decided (see _skip_reason).
    not_reached: dict = {}

    # Independent steps run TOGETHER. Nothing below changes: the wave only pre-computes
    # `executor.run` for a set of steps whose predecessors have all settled, and the
    # per-node code beneath consumes the cached result instead of calling the executor.
    # (KEEP IN LOCKSTEP with orchestrator/workflow_engine.run_workflow.)
    _prefetched: dict = {}
    _prefetch_errors: dict = {}
    _wave_rows: dict = {}  # node_id -> the RUNNING row created before dispatch

    def _settled(nid):
        return nid in context or nid in skipped_ids or nid in not_reached

    for _idx, node in enumerate(order):
        node_id = node['id']
        node_type = node['type']
        # Cooperative cancel: the stop endpoint can only write the DB — honor it
        # at every node boundary so a sync Test run stops at the next node.
        # (KEEP IN LOCKSTEP with orchestrator/workflow_engine.run_workflow.)
        if _cancel_requested(run):
            return _finish_cancelled(run)
        if node_id in skipped_ids:
            continue  # skipped in a prior segment — stays skipped, propagates nothing
        if node_id in done_ids:
            # Already executed in a prior run segment (resume) — but its followed
            # edges must still mark their targets taken, or everything downstream
            # of a resumed pause gets wrongly SKIPPED. Replays the same branch(es)
            # the node recorded when it actually ran.
            selected = _selected_of(context.get(node_id) or {})
            for e in out_edges[node_id]:
                if _edge_follows(e.get('branch'), selected):
                    taken.add(e['target'])
            continue

        if node_id not in taken:
            reason = _skip_reason(in_edges.get(node_id) or [], context, not_reached)
            not_reached[node_id] = reason
            NodeRun.objects.create(
                run=run,
                node_id=node_id,
                node_type=node_type,
                status=NodeRun.Status.SKIPPED,
                completed_at=timezone.now(),
                # BOTH, and `outputs` is the load-bearing one: the run-detail row does not
                # expose `trace`, so a reason written only there is invisible to the run
                # panel. Every reader of these outputs owes `_skip_reason`'s reading of
                # them: a marker that the node did not run, never a result.
                # (KEEP IN LOCKSTEP with orchestrator/workflow_engine.run_workflow.)
                outputs={'not_reached': reason},
                trace=[{'kind': 'not_reached', 'reason': reason}],
            )
            continue  # not on the taken path — skip, don't propagate its edges

        executor = node_registry.get(node_type)
        if executor is None:
            return _fail_run(run, f'no executor registered for node type {node_type!r}')

        # Look for siblings that could run alongside this one. Resolving their bindings
        # here, against a context that cannot change while they run, is what makes the
        # wave safe: none of them can depend on another.
        if (
            parallel
            and node_id not in _prefetched
            and node_id not in _prefetch_errors
            and node_type not in _NEVER_PARALLEL
            and not _cancel_requested(run)
        ):
            _wave = wave_from(
                order,
                _idx,
                taken=taken,
                skipped_ids=skipped_ids,
                done_ids=done_ids,
                prefetched=_prefetched,
                in_nodes=in_nodes,
                settled=_settled,
            )
            _cfgs = resolve_wave_configs(_wave, context, in_nodes) if len(_wave) > 1 else None
            if _cfgs:
                # The rows are created BEFORE the work starts. Creating them after the
                # wave returned meant the panel showed nothing running for the whole
                # sweep and then several steps done at once — the run looked stalled at
                # exactly the moment it was busiest.
                for _n in _wave:
                    _wave_rows[_n['id']] = NodeRun.objects.create(
                        run=run,
                        node_id=_n['id'],
                        node_type=_n['type'],
                        status=NodeRun.Status.RUNNING,
                        started_at=timezone.now(),
                        inputs=_cfgs[_n['id']],
                    )
                _prefetched, _prefetch_errors = _prefetch_wave(
                    _wave,
                    node_registry,
                    run,
                    _cfgs,
                    flusher=lambda nid: _trace_flusher(_wave_rows[nid]),
                )

        node_run = _wave_rows.pop(node_id, None) or NodeRun.objects.create(
            run=run,
            node_id=node_id,
            node_type=node_type,
            status=NodeRun.Status.RUNNING,
            started_at=timezone.now(),
        )

        def _continue_on_failure(message, kind='infra'):
            """on_failure='continue': publish the failure as routable outputs and
            mark this node's 'failure'-edge targets taken. Returns True if the
            failure was routed (the run keeps going), False for the default
            stop-the-run behavior. Reads on_failure from the RAW node config —
            it is a literal, and the resolved config may not exist (binding error)."""
            if (node.get('config') or {}).get('on_failure') != 'continue':  # noqa: B023
                return False
            outputs = {
                'error': {'kind': kind, 'message': message, 'node': node_id, 'ticket_id': ''},  # noqa: B023
                'branch': 'failure',
            }
            node_run.outputs = outputs  # noqa: B023
            node_run.save(update_fields=['outputs'])  # noqa: B023
            context[node_id] = outputs  # noqa: B023
            for e in out_edges[node_id]:  # noqa: B023
                if _edge_follows(e.get('branch'), 'failure'):
                    taken.add(e['target'])
            return True

        # Resolve {{ ref }} bindings before the node sees its config — a broken
        # ref (unknown upstream field) fails the node, not silently binds None.
        try:
            resolved_config = resolve_binding(node.get('config', {}), context)
            # FAN-IN: two or more predecessors reach here unbound (see _translate) — hand
            # the node a dict keyed by node id holding every predecessor that actually
            # produced something. Injected AFTER resolution on purpose: these are
            # already-resolved outputs, and re-running them through resolve_binding would
            # try to interpret a literal '{{ ... }}' inside upstream DATA (a finding body,
            # a diff hunk) as a binding and fail the node.
            # (KEEP IN LOCKSTEP with orchestrator/workflow_engine.run_workflow.)
            _preds = in_nodes.get(node_id) or []
            if len(_preds) > 1 and 'input' not in (node.get('config') or {}):
                resolved_config = {
                    **resolved_config,
                    'input': {p: context[p] for p in _preds if p in context},
                }
        except Exception as exc:
            node_run.status = NodeRun.Status.FAILED
            node_run.error = f'binding error: {exc}'
            node_run.completed_at = timezone.now()
            node_run.save()
            if _continue_on_failure(f'binding error: {exc}'):
                continue
            return _fail_run(run, f'node {node_id!r} binding error: {exc}')

        node_run.inputs = resolved_config
        node_run.save(update_fields=['inputs'])
        ctx = NodeContext(
            node_id=node_id,
            node_type=node_type,
            config=resolved_config,
            inputs=resolved_config,
            run=run,
            _flush=_trace_flusher(node_run),
        )

        started = time.monotonic()
        # PER-ITEM REPEAT: a step handed a LIST runs once per element, in its own context.
        # `all` is how a fan converges again — a gate, a summary or a de-duplication pass
        # needs every item at once. A gate PARKS the run and a loop is a declared no-op, so
        # neither has a per-item meaning and both see the whole list however it arrives.
        # (KEEP IN LOCKSTEP with orchestrator/workflow_engine.run_workflow.)
        _items = resolved_config.get('input')
        _mode = str(resolved_config.get('run_mode') or '').strip().lower()
        _repeat = isinstance(_items, list) and _mode != 'all' and node_type not in _NEVER_REPEAT
        _item_failures = 0
        try:
            if node_id in _prefetch_errors:
                raise _prefetch_errors.pop(node_id)  # re-raised HERE so every existing
            if node_id in _prefetched:  # failure path behaves identically
                outputs, _item_failures, _wtrace, _took = _prefetched.pop(node_id)
                # The work happened off this thread, so the local timer would read ~0 and
                # every parallel step would claim it took no time at all.
                started = time.monotonic() - _took
                for _e in _wtrace:
                    ctx.emit(_e)
            elif _repeat:
                outputs, _item_failures = _run_per_item(executor, ctx, _items)
            else:
                with metrics.capturing(ctx):
                    outputs = executor.run(ctx)
        except PauseSignal as pause:  # gate node — park the run for human approval
            node_run.status = NodeRun.Status.AWAITING_APPROVAL
            node_run.outputs = {'proposals': pause.proposals}
            metrics.settle(node_run, ctx.trace)
            node_run.latency_ms = int((time.monotonic() - started) * 1000)
            node_run.save()
            # Conditional park: a cancel that landed while this node executed must
            # not be overwritten. The node may even have created a fresh PENDING
            # callback the cancel endpoint could not see (launch_run creates it
            # just before pausing) — expire it and finish cancelled instead of
            # resurrecting the run.
            parked = WorkflowRun.objects.filter(
                id=run.id, status=WorkflowRun.Status.RUNNING
            ).update(status=WorkflowRun.Status.AWAITING_APPROVAL)
            if not parked:
                if _cancel_requested(run):
                    node_run.status = NodeRun.Status.SKIPPED
                    node_run.completed_at = timezone.now()
                    node_run.save(update_fields=['status', 'completed_at'])
                    WorkflowRunCallback.objects.filter(
                        workflow_run=run,
                        state=WorkflowRunCallback.State.PENDING,
                    ).update(state=WorkflowRunCallback.State.EXPIRED, fired_at=timezone.now())
                    return _finish_cancelled(run)
                run.refresh_from_db()
                return run
            run.status = WorkflowRun.Status.AWAITING_APPROVAL
            return run
        except Exception as exc:  # node failed — route it (on_failure) or fail the run
            node_run.status = NodeRun.Status.FAILED
            node_run.error = str(exc)
            # A kind-carrying failure (NodeFailure) persists structured outputs so
            # the run panel can badge it (INFRA/AGENT/DELIVERY) + show its remedy —
            # the same {'error': {...}} shape tasks.py writes for launch_run failures.
            # A falsy kind on a NodeFailure defaults to 'infra' so the PERSIST path agrees
            # with the routing path below (which already does `kind or 'infra'`) — without
            # this, a NodeFailure(kind='') fails blankly with no badge and no remedy.
            # Lockstep with workflow_engine's executor. Plain exceptions stay string-only.
            kind = getattr(exc, 'error_kind', '') or (
                'infra' if isinstance(exc, NodeFailure) else ''
            )
            if kind:
                node_run.outputs = {
                    'error': {'kind': kind, 'message': str(exc), 'node': node_id, 'ticket_id': ''}
                }
            for _e in getattr(
                exc, 'workflow_trace', ()
            ):  # a parallel step's trace rides its exception
                ctx.emit(_e)
            metrics.settle(node_run, ctx.trace)
            node_run.latency_ms = int((time.monotonic() - started) * 1000)
            node_run.completed_at = timezone.now()
            node_run.save()
            if _continue_on_failure(str(exc), kind=kind or 'infra'):
                continue
            return _fail_run(run, f'node {node_id!r} failed: {exc}')

        outputs = outputs if _repeat else (outputs or {})
        # A repeated step where SOME items failed is FAILED, not DONE — the run then
        # settles as HANDLED (the tri-state) instead of reading as a clean success. Its
        # outputs still carry EVERY item, errors in place, so the good results flow on.
        # (KEEP IN LOCKSTEP with orchestrator/workflow_engine.run_workflow.)
        node_run.status = NodeRun.Status.FAILED if _item_failures else NodeRun.Status.DONE
        if _item_failures:
            node_run.error = f'{_item_failures} of {len(outputs)} items failed'
        node_run.outputs = outputs
        metrics.settle(node_run, ctx.trace)
        node_run.latency_ms = int((time.monotonic() - started) * 1000)
        node_run.completed_at = timezone.now()
        node_run.save()

        context[node_id] = outputs

        # Mark the targets of followed edges as taken (conditional routing).
        selected = _selected_of(outputs)
        for e in out_edges[node_id]:
            if _edge_follows(e.get('branch'), selected):
                taken.add(e['target'])

    # A cancel that landed after the last node started must still win — a
    # stopped run may never finalize as done/handled (R12 honesty). The write is
    # conditional (WHERE status=RUNNING) so a cancel in the check-to-write gap
    # cannot be clobbered either.
    # Terminal tri-state: 'handled' when any node failed but was routed onward
    # (on_failure='continue'), 'done' when everything succeeded. _fail_run paths
    # stay 'failed'. DB-derived so a resume segment sees prior-segment failures.
    final = (
        WorkflowRun.Status.HANDLED
        if run.node_runs.filter(status=NodeRun.Status.FAILED).exists()
        else WorkflowRun.Status.DONE
    )
    completed_at = timezone.now()
    finalized = WorkflowRun.objects.filter(id=run.id, status=WorkflowRun.Status.RUNNING).update(
        status=final, completed_at=completed_at
    )
    if not finalized:
        if _cancel_requested(run):
            return _finish_cancelled(run)
        run.refresh_from_db()
        return run
    run.status = final
    run.completed_at = completed_at
    return run


def _fail_run(run: WorkflowRun, error: str) -> WorkflowRun:
    # Conditional for the same reason as park/finalize: cancelled is terminal,
    # and a failure racing a cancel must not repaint a stopped run as failed.
    completed_at = timezone.now()
    updated = WorkflowRun.objects.filter(
        id=run.id, status__in=WorkflowRun.NON_TERMINAL_STATUSES
    ).update(status=WorkflowRun.Status.FAILED, error=error, completed_at=completed_at)
    if not updated:
        if _cancel_requested(run):
            return _finish_cancelled(run)
        run.refresh_from_db()
        return run
    run.status = WorkflowRun.Status.FAILED
    run.error = error
    run.completed_at = completed_at
    return run
