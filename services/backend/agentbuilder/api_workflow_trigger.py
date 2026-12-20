"""Starting a run and settling its gate: test-run a definition, trigger the
hardcoded PR review, and approve a paused gate.

Lifted verbatim out of `api_workflow.py` (2026-08-22 file-size paydown).

`router` IS api_workflow.py's router, read once at module scope through the late-bound
view — api_workflow.py binds it before it imports this module, and the decorators below
stay byte-identical because of it. Importing this module is what REGISTERS these routes;
api_workflow.py imports the route modules last, and that import order is the registration
order. Everything else api_workflow defines is read as `aw.<name>` — one address per
helper, never a by-value import, so a test that patches `agentbuilder.api_workflow.<name>`
reaches the real call site.

`_github_token` matters here specifically: `devtools.tests.test_stream_changes` patches
it as `agentbuilder.api_workflow._github_token`, so both routes below read it
through the view rather than importing the name that `github_identity` defines.
"""

from ninja.errors import HttpError

from .api_workflow_ns import aw
from .api_workflow_schemas import GateDecision, RunDefinitionIn
from .graphs import approve_pr_review, run_pr_review
from .integrations.github import GitHubClient
from .models import NodeRun, WorkflowRun
from .rb_github import _github_connector
from .schemas import WorkflowRunDetail

router = aw.router


# --- PR-review trigger + gate (the first end-to-end slice) --------------------


@router.post('/definitions/{def_id}/run/', response=WorkflowRunDetail)
def run_definition_endpoint(request, def_id: int, data: RunDefinitionIn = None):
    """Test-run a saved workflow: translate the builder graph to the engine and
    execute it (real DB queries, gate pause; other node types pass through as
    'not executable yet'). Optional body {'trigger_payload': {...}} threads run
    parameters (e.g. pr_number) into the trigger node's output. Returns the run
    with per-node status."""
    from .run_builder import ConcurrentRunRefused, run_definition

    d = aw._owned_def(request, def_id)
    payload = dict((data.trigger_payload if data else None) or {})
    payload.setdefault('via', 'test-run')
    try:
        run = run_definition(d, owner=d.project.owner, project=d.project, trigger_payload=payload)
    except ConcurrentRunRefused as exc:
        # 409, not 400: nothing is wrong with the request — the same workflow is already
        # running against this PR. Its own message is the whole explanation, so it goes
        # through verbatim rather than wrapped in "Could not run:".
        raise HttpError(409, str(exc))
    except Exception as exc:
        raise HttpError(400, f'Could not run: {exc}')
    run = aw._owned_run(request, run.id)
    return {**aw._run_row(run), 'node_runs': [aw._node_run_row(nr) for nr in run.node_runs.all()]}


@router.post('/pr-review/', response=WorkflowRunDetail)
def trigger_pr_review(request, project_id: int, repo: str, pr_number: int, profile: str = 'normal'):
    """Run the PR-review graph for a PR. Host wires the project's GitHub token +
    Anthropic key; returns the run (AWAITING_APPROVAL with gate proposals, or
    DONE when the review found nothing)."""
    project = aw._get_project(request, project_id)
    run = run_pr_review(
        owner=project.owner,
        project=project,
        repo=repo,
        pr_number=pr_number,
        profile=profile,
        github_client=GitHubClient(aw._github_token(project)),
        reviewer=aw._reviewer(project),
    )
    run = aw._owned_run(request, run.id)
    return {**aw._run_row(run), 'node_runs': [aw._node_run_row(nr) for nr in run.node_runs.all()]}


@router.post('/runs/{run_id}/gate/approve/', response=WorkflowRunDetail)
def approve_gate_endpoint(request, run_id: int, data: GateDecision):
    """Settle a paused gate and resume. Routes by run origin: a builder workflow
    (run.definition set) settles via the generic gate; the hardcoded PR-review run
    executes its GitHub actions."""
    run = aw._owner_run(request, run_id)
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

    if run.definition_id:
        from .run_builder import approve_definition_gate

        gate = run.node_runs.filter(status=NodeRun.Status.AWAITING_APPROVAL).first()
        if not gate:
            raise HttpError(409, 'no paused gate on this run')
        from .exec_launch import MACHINE_PARKED_NODE_TYPES

        if gate.node_type in MACHINE_PARKED_NODE_TYPES:
            # Parked on the RUNNER, NOT on human approval. Settling it as a gate would
            # execute its non-proposals / double-resume; the runner's completion (or the
            # TTL reaper) is the only legitimate un-parker. Read from the shared set
            # because this refused `launch_run` by literal and `await_tickets` — a second
            # node that parks the same way — was silently not covered.
            raise HttpError(
                409,
                'this workflow is waiting on a coding run to finish on the runner — '
                'it resumes automatically; there is nothing to approve',
            )

        def approve(verdict):
            return approve_definition_gate(
                run,
                gate.node_id,
                approved_indices=data.approved_indices,
                project=run.project,
                user=request.user,
                verdict=verdict,
            )
    else:

        def approve(verdict):
            return approve_pr_review(
                run=run,
                approved_indices=data.approved_indices,
                verdict=verdict,
                github_client=GitHubClient(aw._github_token(run.project)),
                connector=_github_connector(run.project, posts_a_review=True),
                reviewer=aw._reviewer(run.project),
                user=request.user,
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
    # If this was a Slack run that just started coding, tell the thread (the Slack
    # Approve button posts its own "building now"; this covers web approval).
    from .tasks import _maybe_notify_slack_building

    _maybe_notify_slack_building(run)
    return {**aw._run_row(run), 'node_runs': [aw._node_run_row(nr) for nr in run.node_runs.all()]}
