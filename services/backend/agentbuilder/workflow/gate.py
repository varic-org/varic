"""Human gate primitive (Level 1 — WS-A A3).

A gate is how a workflow asks a human before it acts. A gate node prepares its
proposed actions, then raises `PauseSignal` — the executor catches it, persists
the proposals on the node's NodeRun, and parks the WorkflowRun at
AWAITING_APPROVAL. Nothing downstream runs. A human decision (approve a subset)
executes the chosen actions and resumes the run from the paused node — the
durable-NodeRun design (Seam 1) means no upstream node re-runs.

A "proposed action" is the generic, connector-agnostic shape the gate emits and
the resume path executes:

    {"integration": "github", "capability": "post_comment",
     "params": {...}, "blast_radius": "reversible", "summary": "..."}

This generalizes the PR-review Proposal model (which was GitHub/comment-specific)
to any connector action behind any gate.
"""

from collections.abc import Mapping
from typing import Any

from django.utils import timezone

from agentbuilder.models import NodeRun, WorkflowRun


class PauseSignal(Exception):
    """Raised by a gate node to park the run pending human approval.

    `proposals` is the list of proposed-action dicts the human will decide on.
    The executor stores them on the gate's NodeRun outputs; it never propagates
    past the executor.
    """

    def __init__(self, proposals: list[dict[str, Any]]):
        super().__init__('workflow paused for approval')
        self.proposals = list(proposals)


def approve_gate(
    run: WorkflowRun,
    node_id: str,
    *,
    approved_indices: list[int],
    node_registry: Mapping[str, Any],
    connectors,
    user=None,
) -> WorkflowRun:
    """Settle a paused gate: execute the human-approved proposed actions via their
    connectors, mark the gate NodeRun DONE, and resume the workflow.

    `approved_indices` selects which of the gate's proposals to execute (the rest
    are rejected). `connectors` is the same `integration_id -> ConnectorHandler`
    provider the node registry uses. If no proposal is approved the run settles to
    REJECTED; otherwise it resumes (and, with nothing downstream, finishes DONE).
    """
    gate_run = run.node_runs.get(node_id=node_id, status=NodeRun.Status.AWAITING_APPROVAL)
    proposals = (gate_run.outputs or {}).get('proposals', [])
    approved = set(approved_indices)

    results: list[dict[str, Any]] = []
    for i, proposal in enumerate(proposals):
        if i not in approved:
            results.append({'index': i, 'decision': 'rejected'})
            continue
        handler = connectors(proposal['integration'])
        result = handler.execute_action(proposal['capability'], proposal.get('params', {}), None)
        results.append({'index': i, 'decision': 'approved', 'result': result})

    gate_run.outputs = {'proposals': proposals, 'results': results}
    gate_run.status = NodeRun.Status.DONE
    gate_run.completed_at = timezone.now()
    gate_run.save(update_fields=['outputs', 'status', 'completed_at'])

    if proposals and not approved:
        # Conditional like every other terminal write: a cancel racing the
        # approval must not be repainted as rejected.
        (
            WorkflowRun.objects.filter(
                id=run.id, status=WorkflowRun.Status.AWAITING_APPROVAL
            ).update(status=WorkflowRun.Status.REJECTED, completed_at=timezone.now())
        )
        run.refresh_from_db()
        return run

    # Lazy: the executor imports PauseSignal from this module, so settling a gate by
    # resuming the run can only reach run_workflow at call time, never at import time.
    from .executor import run_workflow

    return run_workflow(resume=run, node_registry=node_registry)
