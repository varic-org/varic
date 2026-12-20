"""The runner claim endpoints (/runner/next-job, next-job-v2).

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from core.dblock import xact_lock

from .. import (
    api,
    branch_claim,
    branch_naming,
    commit_naming,
    issue_keys,
    local_box,
    requester,
    ticket_claimability,
)
from ..api import NextJobOut, RunnerTokenAuth
from ..extension.trace import trace
from ..issue_key_rule import claimable
from ..knowledge import project_injected_stamp
from ..models import DevToolsTicket, Run, RunJob, RunSession

router = api.router


@router.get('/runner/next-job/', response={200: NextJobOut, 204: None}, auth=RunnerTokenAuth())
def next_job(request, caps: str | None = None):
    GLOBAL_CAP = 4
    CLAIM_LOCK_KEY = 1_000_001  # stable advisory lock key for the runner claim

    with transaction.atomic():
        # Serialize the cap check + claim so two concurrent pollers can't both
        # read "3 in-flight < 4" and both start, blowing the cap.
        xact_lock(CLAIM_LOCK_KEY)

        # Claim-path credential gate: a ticket can reach 'queued' via non-UI paths
        # (direct status patch, seed/import, admin) that never hit _assert_run_allowed.
        # Block the *compute* here, not just the push (M2). 204 = "nothing to do".
        if api._ticket_refusal(request.auth.project) or (
            api._run_gate_enforced(request.auth.project)
            and not api._credentials_valid(request.auth.project)
        ):
            ticket_claimability.warn_claim_blocked_once(request.auth.project.id)
            return 204, None
        ticket_claimability.claim_unblocked(request.auth.project.id)

        # Count global in-flight runs for this project.
        in_flight_global = Run.objects.filter(
            project=request.auth.project,
            status=Run.Status.RUNNING,
        ).count()
        if in_flight_global >= GLOBAL_CAP:
            return 204, None

        # Per-user cap: 1 in-flight run per user across all projects.
        # request.auth is the RunnerToken; project__owner is pre-fetched via select_related.
        in_flight_user = Run.objects.filter(
            owner=request.auth.project.owner,
            status=Run.Status.RUNNING,
        ).count()
        if in_flight_user >= 1:
            return 204, None

        # Claim queued tickets with SKIP LOCKED so concurrent pollers don't
        # race on the same rows. select_related erases the per-ticket reverse-O2O
        # query from _ticket_title; of=('self',) keeps the lock on the ticket rows
        # only (FOR UPDATE can't take the nullable side of the outer join anyway).
        tickets = list(
            DevToolsTicket.objects.select_for_update(skip_locked=True, of=('self',))
            .select_related('extracted_ticket')
            .filter(project=request.auth.project, status='queued')
            .order_by('id')
        )
        # Same-file parallel guard (see next_job_v2): never claim two same-file
        # tickets into one batch — they'd run in parallel against the same file.
        tickets = claimable(request.auth.project, tickets, api._runner_caps(caps))
        tickets = api._select_disjoint_file_subset(tickets)
        if not tickets:
            return 204, None

        now = timezone.now()
        # Create a Run to group all jobs from this single trigger.
        run = Run.objects.create(
            owner=request.auth.project.owner,
            project=request.auth.project,
            status=Run.Status.RUNNING,
            intelligence_level=request.auth.project.intelligence_level,
            harness_config=api._harness_config(request.auth.project),
            execution_mode=local_box.plane(),
            reasoningbank_mode=request.auth.project.effective_reasoningbank_mode(),
            # v1 next_job is sessionless/legacy — no per-session delivery override applies here.
            delivery_mode=request.auth.project.delivery_mode,
            started_at=now,
            **api._rulebook_snapshot(request.auth.project),
        )
        # §2.4: render the product-intent block ONCE per claim and stamp what actually
        # made it into it on every job. injected_context records what was injected, never
        # what existed — a truncated-away entry must not appear here.
        knowledge_block, kb_stamp = project_injected_stamp(request.auth.project)
        job_ids = []
        for ticket in tickets:
            # Mirror: ticket transitions to in_progress only via the job lifecycle.
            ticket.status = 'in_progress'
            ticket.started_at = now
            ticket.save(update_fields=['status', 'started_at'])
            # Job starts as QUEUED, then immediately transitions to RUNNING on claim.
            job = RunJob.objects.create(
                run=run,
                ticket=ticket,
                owner=ticket.owner,
                project=request.auth.project,
                status=RunJob.Status.QUEUED,
                injected_context=dict(kb_stamp),
                can_stop='stop' in api._runner_caps(caps),
            )
            # Transition to RUNNING now (claim step).
            job.status = RunJob.Status.RUNNING
            job.claimed_at = now
            job.heartbeat_at = now
            job.lease_expires_at = now + timedelta(minutes=30)
            job.save(update_fields=['status', 'claimed_at', 'heartbeat_at', 'lease_expires_at'])
            job_ids.append(job.id)
    ext = [tk.id for tk in tickets if str(tk.id).startswith('EXT-')]
    if ext:
        trace(
            '07',
            'runner.claimed',
            build=ext[0][4:],
            ticket=ext[0],
            job=job_ids[0],
            run=run.id,
            project=request.auth.project_id,
        )
    return 200, api.NextJobOut(
        job_id=job_ids[0],
        ticket_id=tickets[0].id,
        job_ids=job_ids,
        ticket_ids=[t.id for t in tickets],
        run_id=run.id,
        intelligence_level=run.intelligence_level,
        harness=run.harness_config,
        execution_mode=run.execution_mode,
        reasoningbank_mode=run.reasoningbank_mode,
        delivery_mode=run.delivery_mode,
        delivery_base_branch='',  # v1 next_job is sessionless — no coding-node delivery base
        ticket_titles=[api._ticket_title(t) for t in tickets],
        # §2.5: v1 has no session, so the stream name comes from the claimed tickets. v1
        # drains ALL queued tickets regardless of lane, so a mixed batch has no single
        # stream name — emit '' rather than picking one lane's name and lying about it.
        stream_name=api._claimed_stream_name(tickets),
        domain_tag=next((t.domain_tag for t in tickets if t.domain_tag), ''),
        knowledge_block=knowledge_block,
        # §7: the approved plan for this batch, snapshot-verified. '' in every ordinary case.
        plan_block=api._claimed_plan_block(request.auth.project, tickets),
        app_env=api._claimed_app_env(request.auth.project),
        audit_body=api._claimed_audit_body(tickets),
        # FB-5 Phase 3 D5: the project's PR title, rendered HERE. '' ⇒ the runner composes
        # its own, byte-for-byte today's title.
        pr_title=api._claimed_pr_title(request.auth.project, tickets, job_ids),
        issue_lines=issue_keys.pr_lines(issue_keys.batch_session(tickets)),
        commit_prefix=commit_naming.claim_prefixes(request.auth.project, tickets),
        requested_by=requester.names(tickets),
        contract_version=api.CONTRACT_VERSION,
    )


@router.get('/runner/next-job-v2/', response={200: NextJobOut, 204: None}, auth=RunnerTokenAuth())
def next_job_v2(request, caps: str | None = None):
    """Prerequisite-aware claim (v2). Identical to next_job EXCEPT it claims only
    queued tickets whose prerequisites are all `done`. Dependent tickets stay
    queued until their prereqs complete, so each dependency level runs in a fresh
    runner session — no orchestrator context ballooning, and selecting one ticket
    never cascades into its dependents. Used by /run-tickets-server-v2. The legacy
    next_job (which drains all queued tickets into one session) is left unchanged.
    """
    CLAIM_LOCK_KEY = 1_000_001  # same lock key as v1 — v1/v2 claims are mutually exclusive

    with transaction.atomic():
        xact_lock(CLAIM_LOCK_KEY)

        project = request.auth.project
        # Close the run-session if the queue is fully drained (safety net; the primary
        # close happens in complete_job when the last ticket finishes).
        api._close_drained_sessions(project)

        # Soft delete, the credential gate, GLOBAL_CAP, prerequisites and lanes: the SAME
        # predicate a box asks before it starts a runner (`ticket_claimability`).
        picked = ticket_claimability.pick_lane(project, api._runner_caps(caps), lock=True)
        if picked is None:
            return 204, None
        chosen_lane, candidates, active_streams = picked

        # Same-file parallel guard, scoped within the chosen lane.
        tickets = api._select_disjoint_file_subset(
            [t for t in candidates if t.stream_id == chosen_lane]
        )
        if not tickets:
            return 204, None

        now = timezone.now()
        own_branch = False
        if chosen_lane is not None:
            # The Stream IS the session (durable, auto_close=False, claim-by-ticket.stream).
            session = active_streams[chosen_lane]
            # Invariant guard: a stream batch must run on its own stream's session/branch.
            # Holds by construction (we filtered tickets to chosen_lane); assert protects
            # future refactors from silently landing a stream's tickets on the wrong branch.
            assert all(t.stream_id == session.id for t in tickets), 'stream/session mismatch'
            if not session.base_branch:
                # The first ticket's title reads better than the lane's own name (a stream
                # created in the UI is already branched at creation, so this path is the
                # lazy one), and `session.name` backs it up. Unsluggable ⇒ `runner/stream-<id>`.
                branch_claim.store(
                    session,
                    lambda: branch_naming.mint_branch(
                        api._ticket_title(tickets[0]) or session.name,
                        f's{session.id}',
                        f'runner/stream-{session.id}',
                        template=issue_keys.naming(project).branch_template,
                        target=session.target_branch or project.default_branch,
                        taken=lambda b: api._branch_taken(project, b),
                        issue=issue_keys.key_of(session),
                    ),
                )
        else:
            # General: reuse the newest active auto-drain session, else create one.
            session = (
                RunSession.objects.filter(
                    project=project, status=RunSession.Status.ACTIVE, auto_close=True
                )
                .order_by('-created_at')
                .first()
            )
            if session is None:
                session = RunSession.objects.create(
                    owner=project.owner,
                    project=project,
                    status=RunSession.Status.ACTIVE,
                )
            # R24: on this computer a General ticket gets its own `feat|fix/<slug>-j<job>`
            # branch, which the runner names when the claim carries no base branch.
            own_branch = local_box.runs_here(project)
            if not session.base_branch and not own_branch:
                # The General lane's session is created unnamed just above, so the first
                # ticket's title is the ONLY naming source here.
                branch_claim.store(
                    session,
                    lambda: branch_naming.mint_branch(
                        api._ticket_title(tickets[0]),
                        f'r{session.id}',
                        f'runner/run-{session.id}',
                        template=issue_keys.naming(project).branch_template,
                        target=project.default_branch,
                        taken=lambda b: api._branch_taken(project, b),
                    ),
                )

        # The early gate validated the PROJECT harness; a workflow-pinned session
        # harness resolves only now, and it can bill providers the project gate
        # never examined. Re-check with the override before any Run row exists —
        # a claim that cannot execute must 204 here, not die at runtime after
        # burning an attempt (scoped re-review C8).
        if session.harness is not None and (
            api._ticket_refusal(request.auth.project, override=session.harness)
            or (
                api._run_gate_enforced(request.auth.project)
                and not api._credentials_valid(
                    request.auth.project, harness_override=session.harness
                )
            )
        ):
            api.logger.warning(
                '[devtools] claim blocked: session %s harness needs a '
                'provider project %s has no credential for',
                session.id,
                request.auth.project.id,
            )
            return 204, None

        run = Run.objects.create(
            owner=request.auth.project.owner,
            project=request.auth.project,
            session=session,
            status=Run.Status.RUNNING,
            intelligence_level=request.auth.project.intelligence_level,
            # Same R11 precedence as delivery below: a workflow launch_run node can pin a
            # harness on its dedicated session; else the project default resolves. The runner
            # only ever sees the resolved dict — the override changes which harness resolves.
            harness_config=api._harness_config(request.auth.project, override=session.harness),
            execution_mode=local_box.plane(),
            reasoningbank_mode=request.auth.project.effective_reasoningbank_mode(),
            # R11: a workflow launch_run node can override delivery on its throwaway session;
            # prefer that, else the project default. Inert ('') for every non-workflow session.
            delivery_mode=(session.delivery_mode or request.auth.project.delivery_mode),
            started_at=now,
            **api._rulebook_snapshot(request.auth.project),
        )
        # §2.4: see next_job — one render per claim, stamped as injected provenance.
        knowledge_block, kb_stamp = project_injected_stamp(request.auth.project)
        job_ids = []
        for ticket in tickets:
            ticket.status = 'in_progress'
            ticket.started_at = now
            ticket.save(update_fields=['status', 'started_at'])
            job = RunJob.objects.create(
                run=run,
                ticket=ticket,
                owner=ticket.owner,
                project=request.auth.project,
                status=RunJob.Status.QUEUED,
                injected_context=dict(kb_stamp),
                can_stop='stop' in api._runner_caps(caps),
            )
            job.status = RunJob.Status.RUNNING
            job.claimed_at = now
            job.heartbeat_at = now
            job.lease_expires_at = now + timedelta(minutes=30)
            job.save(update_fields=['status', 'claimed_at', 'heartbeat_at', 'lease_expires_at'])
            job_ids.append(job.id)
    ext = [tk.id for tk in tickets if str(tk.id).startswith('EXT-')]
    if ext:
        trace(
            '07',
            'runner.claimed',
            build=ext[0][4:],
            ticket=ext[0],
            job=job_ids[0],
            run=run.id,
            project=request.auth.project_id,
        )
    return 200, api.NextJobOut(
        job_id=job_ids[0],
        ticket_id=tickets[0].id,
        job_ids=job_ids,
        ticket_ids=[t.id for t in tickets],
        run_id=run.id,
        base_branch=None if own_branch else session.base_branch,
        # FB-27/FB-30: only ever True for a claimant that advertised `user-branch` — the lane
        # filter above withholds those streams from every other runner.
        base_branch_is_user_owned=session.user_owned_branch,
        intelligence_level=run.intelligence_level,
        harness=run.harness_config,
        execution_mode=run.execution_mode,
        reasoningbank_mode=run.reasoningbank_mode,
        delivery_mode=run.delivery_mode,
        delivery_base_branch=(session.delivery_base_branch if session else '') or '',
        ticket_titles=[api._ticket_title(t) for t in tickets],
        # §2.5: a v2 batch is lane-scoped by construction, so the claimed session's name
        # IS the lane's name. Blank for General (auto-drain sessions are unnamed).
        stream_name=session.name or '',
        domain_tag=next((t.domain_tag for t in tickets if t.domain_tag), ''),
        knowledge_block=knowledge_block,
        # §7: the approved plan for this batch, snapshot-verified. '' in every ordinary case.
        plan_block=api._claimed_plan_block(request.auth.project, tickets),
        app_env=api._claimed_app_env(request.auth.project),
        audit_body=api._claimed_audit_body(tickets),
        # FB-5 Phase 3 D5: the project's PR title, rendered HERE. '' ⇒ the runner composes
        # its own, byte-for-byte today's title.
        pr_title=api._claimed_pr_title(request.auth.project, tickets, job_ids),
        issue_lines=issue_keys.pr_lines(issue_keys.batch_session(tickets)),
        commit_prefix=commit_naming.claim_prefixes(request.auth.project, tickets),
        requested_by=requester.names(tickets),
        contract_version=api.CONTRACT_VERSION,
    )
