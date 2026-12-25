"""Starting a run and settling its gate: test-run a definition and approve a paused gate.

`router` IS api_workflow.py's router, read once at module scope through the late-bound
view — api_workflow.py binds it before it imports this module, and the decorators below
stay byte-identical because of it. Importing this module is what REGISTERS these routes;
api_workflow.py imports the route modules last, and that import order is the registration
order. Everything else api_workflow defines is read as `aw.<name>` — one address per
helper, never a by-value import, so a test that patches `agentbuilder.api_workflow.<name>`
reaches the real call site.
"""

from ninja.errors import HttpError

from . import workflow_seen
from .api_workflow_ns import aw
from .api_workflow_schemas import GateDecision, RunDefinitionIn
from .models import NodeRun, WorkflowRun
from .schemas import WorkflowRunDetail

router = aw.router


@router.post('/definitions/{def_id}/run/', response=WorkflowRunDetail)
def run_definition_endpoint(request, def_id: int, data: RunDefinitionIn = None):
    """Test-run a saved workflow: translate the builder graph to the engine and
    execute it. Optional body {'trigger_payload': {...}} threads run
    parameters (e.g. pr_number) into the trigger node's output. Returns the run
    with per-node status."""
    from .run_builder import ConcurrentRunRefused, run_definition

    d = aw._owned_def(request, def_id)
    payload = dict((data.trigger_payload if data else None) or {})
    payload.setdefault('via', 'test-run')
    try:
        run = run_definition(
            d,
            owner=d.project.owner,
            project=d.project,
            trigger_payload=payload,
            started_by=request.user,
        )
    except ConcurrentRunRefused as exc:
        # 409, not 400: nothing is wrong with the request — the same workflow is already
        # running against this PR. Its own message is the whole explanation, so it goes
        # through verbatim rather than wrapped in "Could not run:".
        raise HttpError(409, str(exc))
    except Exception as exc:
        raise HttpError(400, f'Could not run: {exc}')
    run = aw._owned_run(request, run.id)
    return workflow_seen.run_out(request.user, run)


@router.post('/runs/{run_id}/gate/approve/', response=WorkflowRunDetail)
def approve_gate_endpoint(request, run_id: int, data: GateDecision):
    """Settle a paused gate and resume."""
    run = aw._owner_run(request, run_id)
    workflow_seen.answerable(request.user, run)
    if run.status != WorkflowRun.Status.AWAITING_APPROVAL:
        raise HttpError(409, f'run is {run.status}, not awaiting approval')

    # Reject an unrecognised verdict HERE, before anything posts. GateDecision.verdict is
    # an unconstrained str and build_review used to `.get(verdict, 'COMMENT')` — so
    # 'Approve' or 'REQUEST_CHANGES' silently became a plain comment and the caller got a
    # 200. Normalising also means the canonical key is what reaches GitHub.
    if data.verdict:
        from .review import normalize_verdict

        try:
            data.verdict = normalize_verdict(data.verdict)
        except ValueError as exc:
            raise HttpError(400, str(exc))

    from .run_builder import approve_definition_gate

    gate = run.node_runs.filter(status=NodeRun.Status.AWAITING_APPROVAL).first()
    if not gate:
        raise HttpError(409, 'no paused gate on this run')

    def approve(verdict):
        return approve_definition_gate(
            run,
            gate.node_id,
            approved_indices=data.approved_indices,
            project=run.project,
            user=request.user,
            verdict=verdict,
        )

    # A GitHub rejection (revoked token, protected branch, …) must surface as a clear
    # 400 — not a 500. The post happens before the gate settles, so a failure leaves
    # it awaiting_approval (fix the cause and approve again). One case we recover
    # automatically: GitHub forbids approve/request-changes on your OWN PR — the only
    # allowed action there is a plain comment, so we downgrade the verdict and retry.
    from .integrations.github import GitHubError
    from .workflow.executor import NodeFailure

    try:
        run = approve(data.verdict)
    except NodeFailure as exc:
        # The gate refused to settle because it could not do what approval means (no PR
        # target, no GitHub access). Same contract as a GitHub rejection: 400 carrying the
        # actionable reason, gate left awaiting_approval, approve again after fixing it.
        raise HttpError(400, str(exc))
    except GitHubError as exc:
        if 'own pull request' in str(exc).lower() and (data.verdict or '').lower() != 'comment':
            try:
                run = approve('comment')
            except GitHubError as exc2:
                raise HttpError(400, f'GitHub rejected the review: {aw._github_error_reason(exc2)}')
        else:
            raise HttpError(400, f'GitHub rejected the review: {aw._github_error_reason(exc)}')
    run = aw._owned_run(request, run.id)
    return workflow_seen.run_out(request.user, run)
