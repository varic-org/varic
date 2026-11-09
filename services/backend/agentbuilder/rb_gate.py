"""Settling a paused builder gate: a plain checkpoint, a reply-proposal gate, or a
review gate that posts ONE GitHub review built from the approved findings.

Lifted verbatim out of `run_builder.py` (2026-08-22 file-size paydown). The
ordering note inside `_approve_review_gate` — post BEFORE marking the gate DONE —
is the R91 recovery story rather than a style choice, and moved with the body.

Everything run_builder-level is read through `rb` (see rb_ns.py), including these
three calling each other: `patch('agentbuilder.run_builder.approve_definition_gate')`
is what test_slack_interactions pins, so run_builder must stay the address.
"""

from .findings import _findings_from
from .models import NodeRun, WorkflowRun
from .rb_github import no_github_access
from .rb_ns import rb
from .workflow.executor import NodeFailure, approve_gate, run_workflow


def approve_definition_gate(run, node_id, *, approved_indices, project, user=None, verdict=None):
    """Settle a paused builder gate. A REVIEW gate (proposals are review findings)
    aggregates the approved findings into ONE GitHub review; any other gate is a
    plain checkpoint that resumes the run."""
    gate_run = run.node_runs.filter(
        node_id=node_id, status=NodeRun.Status.AWAITING_APPROVAL
    ).first()
    proposals = (gate_run.outputs or {}).get('proposals', []) if gate_run else []
    if proposals and all(p.get('kind') == 'review_finding' for p in proposals):
        return rb._approve_review_gate(run, gate_run, proposals, approved_indices, project, verdict)
    if proposals and all(p.get('kind') == 'reply_proposal' for p in proposals):
        return rb._approve_reply_gate(run, gate_run, proposals, approved_indices, project)
    return approve_gate(
        run,
        node_id,
        approved_indices=approved_indices,
        node_registry=rb._registry(project),
        connectors=lambda i: rb._NoopHandler(),
        user=user,
    )


def _approve_reply_gate(run, gate_run, proposals, approved_indices, project):
    """Settle a reply-proposal gate: record the per-item decisions and resume. The
    downstream reply node posts ONLY the approved ones. Zero approvals is NOT a
    run rejection — the sibling fix path (and its own gate) must live on; the
    reply node just posts nothing."""
    from django.utils import timezone

    approved = {i for i in approved_indices if 0 <= i < len(proposals)}
    results = [
        {'index': i, 'decision': 'approved' if i in approved else 'rejected'}
        for i in range(len(proposals))
    ]
    gate_run.outputs = {'proposals': proposals, 'results': results}
    gate_run.status = NodeRun.Status.DONE
    gate_run.completed_at = timezone.now()
    gate_run.save(update_fields=['outputs', 'status', 'completed_at'])
    return run_workflow(resume=run, node_registry=rb._registry(project))


def _approve_review_gate(run, gate_run, proposals, approved_indices, project, verdict):
    """Post one GitHub review from the approved findings, then resume. Idempotent by
    construction: posts before the gate is marked DONE, so a resume can't re-post.

    That ordering is also the recovery story, so do not reorder: a post that cannot happen
    raises with the gate still AWAITING_APPROVAL, the human fixes the cause and approves
    again; a post that succeeded can never be replayed by a resume.

    Used to have an `if conn:` with NO else — a project without an agentbuilder GitHub
    Connection posted nothing, settled the gate DONE and finished the run DONE. A human who
    clicked Approve was shown success for a review that never reached GitHub (R12). Both
    causes are now honest failures, and the connection lookup itself falls back to the
    project's own credential (_github_connector)."""
    from django.utils import timezone

    from .review import build_review

    approved = {i for i in approved_indices if 0 <= i < len(proposals)}
    approved_findings = _findings_from([proposals[i] for i in sorted(approved)])
    # diff + repo/number + the overall summary come from the upstream review node.
    diff, repo, number, summary = '', None, None, ''
    for nr in run.node_runs.all():
        for out in rb._as_dicts(nr.outputs or {}):
            # THE PR's OWN DIFF, not a slice of it. A lens that repeated over groups
            # publishes `diff` too — its group's slice — and taking that one left
            # `reviewable_lines` covering a handful of files, so every finding outside
            # them could not anchor and the whole review posted as prose with NOT ONE
            # inline comment. The fetch is the output carrying `diff` WITH the PR number;
            # a slice carries neither `repo` nor `number`.
            if out.get('diff') and out.get('number'):
                diff = out['diff']
                repo = out.get('repo') or repo
                number = out.get('number') or number
            elif out.get('review') and 'findings' in out:
                # No fetch on this run: a slice beats nothing, but never overrides a
                # whole diff already found.
                diff = diff or out.get('diff', '')
                repo = out.get('repo') or repo
                number = out.get('number') or number
                summary = out.get('summary') or summary
            # The prose comes from a `Write the summary` step when the graph has one: a
            # declared `body`, not the per-lens `summary` line. Prefer it when present.
            # (KEEP IN LOCKSTEP with orchestrator/workflow_engine._approve_review_gate.)
            if isinstance(out.get('body'), str) and out['body'].strip():
                summary = out['body']
    if repo is None and proposals:  # fallback to the proposal's carried params
        repo = (proposals[0].get('params') or {}).get('repo')
        number = (proposals[0].get('params') or {}).get('number')

    review_result = None
    if approved_findings and not (repo and number):
        raise NodeFailure(
            'the review was approved but there is no PR to post it to — nothing '
            'was posted. Nothing has changed; you can approve again.',
            kind='infra',
        )
    if approved_findings:
        # The shared varic-bot may sign a review, and this is the review.
        connector = rb._github_connector(project, posts_a_review=True)
        if connector is None:
            raise NodeFailure(
                no_github_access(project, 'the review was approved but cannot be posted')
                + ' Then approve again.',
                kind='infra',
            )
        payload = build_review(
            approved_findings, diff, verdict=verdict, header=(summary or '').strip()
        )
        review_result = connector.execute_action(
            'post_review', {'repo': repo, 'number': int(number), **payload}
        )

    results = [
        {'index': i, 'decision': 'approved' if i in approved else 'rejected'}
        for i in range(len(proposals))
    ]
    gate_run.outputs = {'proposals': proposals, 'results': results, 'review': review_result}
    if review_result is not None:
        # WHO it posted as. _github_connector's varic-bot fallback means a project with no
        # credential of its own now posts under a shared identity where it used to post
        # nothing — surface the byline rather than let an owner discover it on the PR (R91).
        gate_run.outputs['posted_as'] = rb._posting_identity(project, posts_a_review=True)
    if review_result is None and not approved_findings:
        gate_run.outputs['note'] = 'No findings were approved — nothing was posted to the PR.'
    gate_run.status = NodeRun.Status.DONE
    gate_run.completed_at = timezone.now()
    gate_run.save(update_fields=['outputs', 'status', 'completed_at'])

    if proposals and not approved:
        run.status = WorkflowRun.Status.REJECTED
        run.completed_at = timezone.now()
        run.save(update_fields=['status', 'completed_at'])
        return run
    return run_workflow(resume=run, node_registry=rb._registry(project))
