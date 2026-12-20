"""Workflow recipes — seed graphs over the generic engine (Level 2 — T2.1).

Re-expresses the M0–M6 PR-review agent as a real WorkflowDefinition graph run
through `run_workflow`, with no behavior change: read the PR diff → review it →
turn findings into post_comment proposals → human gate. This is the conformance
proof that the generic platform subsumes the hardcoded pipeline — same inputs,
same proposals, same approval semantics, but now as data (nodes + edges) the
builder canvas could have produced.

`pr_review_graph()` returns the portable (secret-free) nodes+edges. `run_pr_review`
wires the host-bound dependencies (a GitHub client, a Reviewer) and executes it.
"""

from typing import Any

from .github_voice import byline
from .integrations.database import DatabaseConnector
from .integrations.github import GitHubConnector
from .models import WorkflowRun
from .nodes import build_node_registry, connector_provider
from .workflow.executor import approve_gate, run_workflow

GATE_NODE_ID = 'gate'


def pr_review_graph() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The PR-review workflow as a portable graph (no secrets, no host binding).

    trigger → read(pr.diff) → review → propose_comments → gate. Every cross-node
    reference is a {{ ref }} binding, so this is exactly what the canvas saves.
    """
    nodes = [
        {
            'id': 'start',
            'type': 'trigger',
            'config': {
                'repo': '{{ trigger.repo }}',
                'pr_number': '{{ trigger.pr_number }}',
                'profile': '{{ trigger.profile }}',
            },
        },
        {
            'id': 'read',
            'type': 'read',
            'integration': 'github',
            'capability': 'pr.diff',
            'config': {
                'integration': 'github',
                'capability': 'pr.diff',
                'params': {'repo': '{{ trigger.repo }}', 'number': '{{ trigger.pr_number }}'},
            },
        },
        {
            'id': 'review',
            'type': 'review',
            'config': {
                'diff': '{{ read.value }}',
                'profile': '{{ trigger.profile }}',
            },
        },
        {
            'id': 'propose',
            'type': 'propose_comments',
            'config': {
                'integration': 'github',
                'capability': 'post_comment',
                'repo': '{{ trigger.repo }}',
                'number': '{{ trigger.pr_number }}',
                'findings': '{{ review.findings }}',
            },
        },
        {
            'id': GATE_NODE_ID,
            'type': 'gate',
            'config': {
                'proposals': '{{ propose.proposals }}',
            },
        },
    ]
    edges = [
        {'source': 'start', 'target': 'read'},
        {'source': 'read', 'target': 'review'},
        {'source': 'review', 'target': 'propose'},
        {'source': 'propose', 'target': GATE_NODE_ID},
    ]
    return nodes, edges


def pr_review_registry(*, github_client, reviewer):
    """The host-bound node registry + connector provider for a PR-review run."""
    connectors = connector_provider({'github': GitHubConnector(github_client)})
    registry = build_node_registry(connectors=connectors, reviewer=reviewer)
    return registry, connectors


def run_pr_review(*, owner, project, repo, pr_number, profile='normal', github_client, reviewer):
    """Run PR-review as a graph. Returns the WorkflowRun — AWAITING_APPROVAL with
    proposals on the gate NodeRun, or DONE when the review found nothing."""
    registry, _ = pr_review_registry(github_client=github_client, reviewer=reviewer)
    nodes, edges = pr_review_graph()
    return run_workflow(
        owner=owner,
        project=project,
        nodes=nodes,
        edges=edges,
        node_registry=registry,
        trigger_payload={'repo': repo, 'pr_number': pr_number, 'profile': profile, 'via': 'graph'},
    )


def approve_pr_review(
    *, run, approved_indices, github_client, reviewer, user=None, verdict=None, connector=None
):
    """Approve a subset of a paused PR-review gate and post ONE GitHub review.

    Unlike the generic gate (which executes each approved proposal independently),
    a PR review is a single artifact: the approved findings become one
    `create_review` — a summary + inline line comments + a verdict
    (APPROVE / COMMENT / REQUEST_CHANGES). `verdict` overrides the auto-suggestion
    (critical → request changes, else comment). Rejecting everything settles the
    run REJECTED and posts nothing.

    `connector` posts it (`github_voice.VoiceConnector`: as whoever the workspace chose); without
    one, `github_client`'s account does.

    Idempotent by construction: the review posts here, THEN the gate is marked DONE
    and the run resumes — a resume never re-enters the gate, so it can't double-post.
    """
    from django.utils import timezone

    from .models import NodeRun
    from .review import build_review

    gate_run = run.node_runs.get(node_id=GATE_NODE_ID, status=NodeRun.Status.AWAITING_APPROVAL)
    proposals = (gate_run.outputs or {}).get('proposals', [])
    approved = {i for i in approved_indices if 0 <= i < len(proposals)}

    # Findings + diff come from the already-DONE upstream nodes — no re-run, and the
    # gate proposals are built in findings order so an index maps to a finding.
    review_out = run.node_runs.get(node_id='review').outputs or {}
    findings = review_out.get('findings', []) or []
    diff = (run.node_runs.get(node_id='read').outputs or {}).get('value', '') or ''
    payload_trigger = run.trigger_payload or {}
    repo = payload_trigger.get('repo')
    number = payload_trigger.get('pr_number')

    approved_findings = [findings[i] for i in sorted(approved) if i < len(findings)]
    review_result = None
    if approved_findings:
        payload = build_review(
            approved_findings,
            diff,
            verdict=verdict,
            header=(review_out.get('summary') or '').strip(),
        )
        connector = connector or GitHubConnector(github_client)
        review_result = connector.execute_action(
            'post_review', {'repo': repo, 'number': number, **payload}
        )

    results = [
        {'index': i, 'decision': 'approved' if i in approved else 'rejected'}
        for i in range(len(proposals))
    ]
    gate_run.outputs = {'proposals': proposals, 'results': results, 'review': review_result}
    if review_result is not None:
        gate_run.outputs.update(byline(connector))
    gate_run.status = NodeRun.Status.DONE
    gate_run.completed_at = timezone.now()
    gate_run.save(update_fields=['outputs', 'status', 'completed_at'])

    if proposals and not approved:
        run.status = WorkflowRun.Status.REJECTED
        run.completed_at = timezone.now()
        run.save(update_fields=['status', 'completed_at'])
        return run

    registry, _ = pr_review_registry(github_client=github_client, reviewer=reviewer)
    return run_workflow(resume=run, node_registry=registry)


# --- second template: stuck-job triage (proves genericity beyond GitHub) ------
#
# A different connector (database), a different capability shape (a query that
# returns a collection + a DESTRUCTIVE action), the same generic engine + gate.
# Per-row fan-out happens inside propose_resets; a true for-each loop node (so the
# DIAGNOSE step can run per row) is the deferred WS-A ticket.


def db_triage_graph() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """trigger → query(stuck_jobs) → propose_resets → gate. Secret-free graph."""
    nodes = [
        {'id': 'start', 'type': 'trigger', 'config': {}},
        {
            'id': 'find',
            'type': 'query',
            'config': {
                'integration': 'database',
                'capability': 'stuck_jobs',
                'params': {},
            },
        },
        {
            'id': 'propose',
            'type': 'propose_resets',
            'config': {
                'integration': 'database',
                'capability': 'reset_row',
                'rows': '{{ find.rows }}',
            },
        },
        {'id': GATE_NODE_ID, 'type': 'gate', 'config': {'proposals': '{{ propose.proposals }}'}},
    ]
    edges = [
        {'source': 'start', 'target': 'find'},
        {'source': 'find', 'target': 'propose'},
        {'source': 'propose', 'target': GATE_NODE_ID},
    ]
    return nodes, edges


def db_triage_registry(*, database_client):
    connectors = connector_provider({'database': DatabaseConnector(database_client)})
    return build_node_registry(connectors=connectors), connectors


def run_db_triage(*, owner, project, database_client):
    """Run stuck-job triage as a graph. AWAITING_APPROVAL with one reset proposal
    per stuck row, or DONE when nothing is stuck."""
    registry, _ = db_triage_registry(database_client=database_client)
    nodes, edges = db_triage_graph()
    return run_workflow(
        owner=owner,
        project=project,
        nodes=nodes,
        edges=edges,
        node_registry=registry,
        trigger_payload={'via': 'cron'},
    )


def approve_db_triage(*, run, approved_indices, database_client, user=None):
    registry, connectors = db_triage_registry(database_client=database_client)
    return approve_gate(
        run,
        GATE_NODE_ID,
        approved_indices=approved_indices,
        node_registry=registry,
        connectors=connectors,
        user=user,
    )
