"""Job completion, heartbeat, log upload and runner-side ticket reads.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

import json
import re
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from ninja.errors import HttpError

from core import background
from credentials_core.secret_shapes import SHAPE

from .. import api, issue_key_rule, trackers
from ..api import RunnerTokenAuth
from ..extension.trace import trace
from ..models import DevToolsTicket, Run, RunJob
from ..schemas import CompleteJobRequest, JobLogRequest, RunnerTicketPatch, TicketRow

router = api.router


def _project_secrets(project) -> list:
    """Every credential value this project hands a runner: its model keys, its server's key and
    its ChatGPT sign-in's tokens. A key of no known shape (a self-hosted server's) is caught by
    value only."""
    from .. import agents_chatgpt
    from ..credresolve import model_keys, servers_for

    servers = [s.get('auth_token') for s, _ in servers_for(project)]
    found = [*model_keys(project).values(), *servers]
    if auth := agents_chatgpt.stored(project):
        found += (json.loads(auth).get('tokens') or {}).values()
    return [s for s in found if isinstance(s, str) and len(s) >= 8]


def _redact_error_secrets(text: str, project=None) -> str:
    """Scrub credential material from a runner-reported error_message before it is
    persisted/rendered (defense in depth — the runner scrubs too, but old/third-party
    runners may not): URL userinfo (https://user:token@host), token-shaped strings, and
    with `project` every credential value it was handed."""
    if not text:
        return text
    for secret in _project_secrets(project) if project is not None else ():
        text = text.replace(secret, '***')
    text = re.sub(r'(https?://)[^@/\s]+@', r'\1***@', text)
    return SHAPE.sub('***', text)


# A blocked ticket must say WHY on the board. Before this, a failed job's reason lived only
# on the RunJob row: S19-001 went blocked with `last_run_note` empty and the actual cause
# ("Could not create worktree … already exists") took a database dig to find. From the board
# it was a ticket that stopped for no stated reason. Every plane that blocks a ticket writes its
# note through this one function (`tasks/runs.py::requeue_lost` too), so the board reads the same.
_NOTE_MAX = 300


def _blocked_note(error_kind: str, error_message: str) -> str:
    """One short, human line for `last_run_note` when a failed job blocks a ticket.

    Never a raw traceback (first meaningful line only, whitespace collapsed) and never a
    secret (_redact_error_secrets). Always non-empty: 'the runner said nothing' is itself
    the diagnosis a human needs."""
    text = ' '.join(_redact_error_secrets((error_message or '').strip()).split())
    kind = (error_kind or '').strip()
    if not text:
        text = (
            f'the runner reported no reason ({kind}).' if kind else 'the runner reported no reason.'
        )
        return f'⚠ Run failed — {text}'[:_NOTE_MAX]
    head = f'⚠ Run failed ({kind}): ' if kind else '⚠ Run failed: '
    room = _NOTE_MAX - len(head)
    return head + (text if len(text) <= room else text[: room - 1].rstrip() + '…')


def _stamp_extension_mark_results(job, mark_results) -> None:
    """Settle an extension build's per-mark ledger from the completion payload
    (EVIDENCE_THROUGH_PLAN §4 — the outcome channel's server half).

    Fires only for a run that carries the build's envelope ticket (`EXT-<build_id>`)
    or that explicitly reported results; every other completion is untouched. The
    ledger is found through the tickets' STREAM (`find_build_for_stream` — one build
    is one stream), so a run with no extension build behind it ignores the field.
    An envelope run that reported NOTHING still stamps: `record_mark_results([])`
    flips every pending row to the visible `no_outcome` state — a bug surfaced,
    never a mark swallowed. The caller wraps this in a blanket except: stamping the
    ledger must never break job completion.
    """
    from ..extension import verdicts as extension_verdicts

    if job.run is not None:
        ticket_ids = list(RunJob.objects.filter(run=job.run).values_list('ticket_id', flat=True))
        tickets = list(DevToolsTicket.objects.filter(id__in=ticket_ids).only('id', 'stream_id'))
    else:
        tickets = [job.ticket]
    envelope = next((t for t in tickets if str(t.id).startswith('EXT-')), None)
    results = [
        {'key': item.key, 'outcome': item.outcome, 'sha': item.sha, 'reason': item.reason}
        for item in (mark_results or [])
    ]
    if envelope is None and not results:
        return
    ordered = ([envelope] if envelope is not None else []) + [t for t in tickets if t != envelope]
    build = None
    for ticket in ordered:
        build = extension_verdicts.find_build_for_stream(ticket.stream_id)
        if build is not None:
            break
    if build is None:
        return  # mark_results on a run with no extension build behind it — ignored.
    summary = extension_verdicts.record_mark_results(build, results)
    trace(
        '08',
        'runner.settled',
        build=build.build_id,
        job=job.id,
        reported=len(results),
        summary=summary,
    )
    api.logger.info(
        '[devtools] job %s stamped extension build %s marks: %s', job.id, build.build_id, summary
    )


@router.get('/runner/tickets/', response=list[TicketRow], auth=RunnerTokenAuth())
def runner_list_tickets(request):
    tickets = list(
        DevToolsTicket.objects.filter(project=request.auth.project)
        .select_related('project')
        .annotate(latest_pr_url=api._latest_pr_urls())
        .order_by('id')
    )
    facts = api.api_delivery.run_facts(tickets)
    return [api._ticket_to_row(t, facts) for t in tickets]


@router.patch('/runner/tickets/{ticket_id}/', response=TicketRow, auth=RunnerTokenAuth())
def runner_patch_ticket(request, ticket_id: str, data: RunnerTicketPatch):
    api._validate_id(ticket_id, 'ticket_id')
    try:
        ticket = DevToolsTicket.objects.get(id=ticket_id, project=request.auth.project)
    except DevToolsTicket.DoesNotExist:
        raise HttpError(404, 'Ticket not found')
    update_fields = []
    if data.runner_branch is not None:
        ticket.runner_branch = data.runner_branch
        update_fields.append('runner_branch')
    if data.last_cost_usd is not None:
        ticket.last_cost_usd = data.last_cost_usd
        update_fields.append('last_cost_usd')
    if data.last_turns is not None:
        ticket.last_turns = data.last_turns
        update_fields.append('last_turns')
    if data.last_run_note is not None:
        ticket.last_run_note = data.last_run_note[:600]
        update_fields.append('last_run_note')
    if data.review_note is not None:
        ticket.review_note = data.review_note[:600]
        update_fields.append('review_note')
    if data.current_status is not None and data.new_status is not None:
        if ticket.status != data.current_status:
            raise HttpError(409, f'Ticket status was not {data.current_status}')
        if not DevToolsTicket.is_legal_transition(ticket.status, data.new_status):
            raise HttpError(409, f'Illegal transition: {ticket.status} → {data.new_status}')
        ticket.status = data.new_status
        if data.new_status == 'in_progress':
            ticket.started_at = timezone.now()
        update_fields.extend(['status', 'started_at'])
    if update_fields:
        ticket.save(update_fields=update_fields)
    return api._ticket_to_row(ticket)


@router.post(
    '/runner/jobs/{job_id}/complete/', response={200: None, 404: None}, auth=RunnerTokenAuth()
)
def complete_job(request, job_id: int, data: CompleteJobRequest):
    try:
        job = RunJob.objects.select_related('run').get(id=job_id)
        if job.project != request.auth.project:
            return 404, None
    except RunJob.DoesNotExist:
        return 404, None

    # Idempotency guard: ignore if job is already in a terminal state (partial fix for S8).
    terminal_statuses = {RunJob.Status.DONE, RunJob.Status.FAILED}
    if job.status in terminal_statuses:
        return 200, None

    # Lease-lost guard (2026-08-29): a non-RUNNING, non-terminal job is one the
    # lease-expiry reaper reset to QUEUED while this runner was dark — its ticket may
    # already be claimed by a SECOND run. Accepting this completion would mirror stale
    # state onto the ticket and settle ledgers a live run still owns; two executions
    # racing pushes on one branch is the failure this 409 exists to stop. Honest
    # refusal, never a silent drop: the runner logs it and abandons the job (its
    # _post_with_retry treats 409 as terminal). Not a response-SHAPE change, so no
    # CONTRACT_VERSION bump (docs/CONTRACT.md: the counter versions payload shapes).
    #
    # The guard is the terminal WRITE itself, not a read beside it: a reaper firing
    # between a status read and a save() would leave job DONE over QUEUED and the
    # ticket 'queued' over 'done' — a finished ticket re-runs. CAS on RUNNING; 0 rows
    # ⇒ re-read and answer honestly (terminal ⇒ the idempotent 200, else the 409).
    now = timezone.now()
    claimed = RunJob.objects.filter(id=job.id, status=RunJob.Status.RUNNING).update(
        status=data.status, completed_at=now, updated_at=now
    )
    if not claimed:
        job.refresh_from_db()
        if job.status in terminal_statuses:
            return 200, None
        raise HttpError(
            409,
            'This job’s lease expired and it was requeued — the result was not recorded. '
            'Abandon this job; the work will be re-claimed.',
        )
    job.status = data.status
    job.completed_at = now

    update_fields = []

    # Completion is the small, must-succeed signal. The log ships separately via
    # /jobs/{id}/log/. Only store inline when an old runner still sends log_text
    # (back-compat) — an empty/absent log is fine and must not block completion.
    log_text = data.log_text or ''
    if log_text:
        try:
            uri = api.get_log_store().put(job, log_text)
            job.log_uri = uri
            job.log_size_bytes = len(log_text.encode('utf-8'))
            job.log_stored_at = now
            job.log_text = ''
        except Exception:
            api.logger.exception(
                'logstore.put failed for job %s — falling back to log_text', job.id
            )
            job.log_text = log_text
            job.log_uri = ''
            job.log_size_bytes = None
            job.log_stored_at = None
        update_fields += ['log_text', 'log_uri', 'log_size_bytes', 'log_stored_at']

    # ReasoningBank provenance: which lessons this job's worker saw at recall time.
    if data.recalled_lesson_ids:
        job.recalled_lesson_ids = data.recalled_lesson_ids
        update_fields.append('recalled_lesson_ids')
        # §2.4 injected-context, lesson half. Recalled ≠ injected: under shadow/off the
        # runner recalls for observation and the lessons never enter the prompt (§2.5),
        # so copying recalled ids in unconditionally would rebuild the shadow bug inside
        # the field that exists to expose it. The run snapshot is the authority — it was
        # stamped at claim precisely so a mid-flight toggle cannot rewrite history.
        mode = (job.run.reasoningbank_mode if job.run else '') or 'off'
        ctx = dict(job.injected_context or {})
        ctx['lesson_ids'] = list(data.recalled_lesson_ids) if mode == 'on' else []
        job.injected_context = ctx
        update_fields.append('injected_context')

    # Structural PR link (additive; old runners omit it). Stored per-job, denormalized
    # onto the Run at the terminal transition below.
    if data.pr_url:
        job.pr_url = data.pr_url
        update_fields.append('pr_url')
        trackers.after_pr(job.ticket.stream_id if job.ticket else None, data.pr_url)
        job.pr_note = _redact_error_secrets(data.pr_note, job.run.project)[:300]
        update_fields.append('pr_note')

    # Structured failure reason (additive; old runners omit it). Stored per-job,
    # denormalized onto the Run at the terminal transition below. Defensively scrub
    # credential material (URL userinfo / token-shaped strings) — the message can
    # carry git/gh stderr, and this field renders verbatim in the UI.
    if data.error_kind or data.error_message:
        job.error_kind = data.error_kind
        job.error_message = _redact_error_secrets(data.error_message, job.run.project)
        update_fields += ['error_kind', 'error_message']
    if data.delivery_failure_kind:
        from .delivery import KINDS, SERVER_TEXT_MAX

        kind = data.delivery_failure_kind
        job.delivery_failure_kind = kind if kind in KINDS else 'other'
        job.delivery_server_text = _redact_error_secrets(
            data.delivery_server_text, job.run.project
        )[:SERVER_TEXT_MAX]
        update_fields += ['delivery_failure_kind', 'delivery_server_text']
        issue_key_rule.note_refusal(
            job.run.project, job.delivery_failure_kind, data.delivery_server_text
        )

    job.save(update_fields=update_fields)

    # Mirror terminal status onto the ticket — job lifecycle is the single source of truth.
    # §2.3: the runner computes domain_tag from the run's touched paths; the control plane
    # only persists it. Stamped on ANY completion (a failed run still touched files) but
    # never blanked by an old runner that omits the field.
    ticket_fields = []
    ticket_status = 'done' if data.status == 'done' else 'blocked'
    if job.ticket.status == 'in_progress':
        job.ticket.status = ticket_status
        ticket_fields.append('status')
        if ticket_status == 'blocked':
            # Say WHY on the board. Only inside the in_progress guard: a runner that
            # already PATCHed a richer, ticket-specific note also moved the ticket OUT of
            # in_progress, so its wording survives and this coarser fallback covers exactly
            # the runs that died before any ticket-level reporting (worktree/claim/infra).
            job.ticket.last_run_note = api._blocked_note(
                data.error_kind, _redact_error_secrets(data.error_message, job.run.project)
            )
            ticket_fields.append('last_run_note')
    if data.domain_tag:
        job.ticket.domain_tag = data.domain_tag[:30]
        ticket_fields.append('domain_tag')
    if ticket_fields:
        job.ticket.save(update_fields=ticket_fields)

    # Update the parent Run status based on sibling jobs.
    if job.run is not None:
        sibling_jobs = list(
            RunJob.objects.filter(run=job.run)
            .order_by('id')
            .values_list('status', 'pr_url', 'error_kind', 'error_message')
        )
        all_terminal = all(
            s in (RunJob.Status.DONE, RunJob.Status.FAILED) for s, _, _, _ in sibling_jobs
        )
        any_failed = any(s == RunJob.Status.FAILED for s, _, _, _ in sibling_jobs)
        if all_terminal:
            run = job.run
            run.status = Run.Status.FAILED if any_failed else Run.Status.DONE
            run.completed_at = now
            # One PR per batch (one branch ⇒ one PR), so the first non-empty job
            # pr_url IS the run's PR. Blank for branch delivery-mode / failures.
            run.pr_url = next((p for _, p, _, _ in sibling_jobs if p), '')
            # Honest workflow status: denormalize the FIRST failed job's structured
            # error onto the Run. Blank on success / when no job reported one.
            run.error_kind, run.error_message = next(
                ((k, m) for s, _, k, m in sibling_jobs if s == RunJob.Status.FAILED and (k or m)),
                ('', ''),
            )
            run.save(
                update_fields=['status', 'completed_at', 'pr_url', 'error_kind', 'error_message']
            )
            # Workflow launch_run resume: if a parked workflow is waiting on one of
            # this run's tickets, fire the resume OUT OF BAND — a fire-and-forget
            # task enqueued after this write commits, so a bad workflow node can
            # never wedge the runner's completion path. Failed runs resume too
            # (the node reports run_status='failed' instead of parking forever).
            try:
                from agentbuilder.models import WorkflowRunCallback

                ticket_ids = list(
                    RunJob.objects.filter(run=run).values_list('ticket_id', flat=True)
                )
                if WorkflowRunCallback.objects.filter(
                    ticket_id__in=ticket_ids, state=WorkflowRunCallback.State.PENDING
                ).exists():
                    from agentbuilder.tasks import resume_workflow_from_run

                    run_id = run.id
                    transaction.on_commit(
                        lambda: background.submit(resume_workflow_from_run, run_id)
                    )
            except Exception:
                api.logger.exception('workflow resume enqueue failed for run %s', run.id)

    # EVIDENCE_THROUGH_PLAN §4: an extension-envelope run's per-mark results settle
    # the build's ledger. Defensive end to end — a ledger that cannot be stamped is
    # logged and the completion still succeeds (the job lifecycle is the queue's
    # spine; the ledger is an audit surface hanging off it).
    try:
        _stamp_extension_mark_results(job, data.mark_results)
    except Exception:
        api.logger.exception('extension mark stamping failed for job %s', job.id)

    # A project that runs here on a Claude subscription: this run is the only check its
    # token ever gets. Never in the way of the completion.
    try:
        api._vouch_from_run(
            job.project,
            ok=data.status == 'done',
            since=job.claimed_at,
            model=((job.run.harness_config if job.run else None) or {}).get('worker_model'),
            error_kind=data.error_kind,
            error_message=data.error_message,
        )
    except Exception:
        api.logger.exception('credential stamp from run failed for job %s', job.id)

    # "Used before": the model this run finished on, when its provider's are looked up live.
    if data.status == 'done' and job.run is not None:
        from .. import provider_models

        worker = (job.run.harness_config or {}).get('worker_model')
        provider_models.record_stored(job.project.workspace, worker, job.run.owner)

    # Close the run-session once the drain's queue is empty (the last ticket finished).
    # Primary close point; next_job_v2 has a polling safety net.
    api._close_drained_sessions(request.auth.project)

    return 200, None


@router.post('/runner/jobs/{job_id}/log/', response={200: None, 404: None}, auth=RunnerTokenAuth())
def upload_job_log(request, job_id: int, data: JobLogRequest):
    """Best-effort log upload, decoupled from completion. The runner marks a job
    done via /complete/ (tiny, retried payload) and ships the transcript here
    separately, so a slow/failed log POST never wedges the queue. Idempotent."""
    try:
        job = RunJob.objects.get(id=job_id)
        if job.project != request.auth.project:
            return 404, None
    except RunJob.DoesNotExist:
        return 404, None

    now = timezone.now()
    log_text = data.log_text or ''
    try:
        uri = api.get_log_store().put(job, log_text)
        job.log_uri = uri
        job.log_size_bytes = len(log_text.encode('utf-8'))
        job.log_stored_at = now
        job.log_text = ''
    except Exception:
        api.logger.exception('logstore.put failed for job %s — falling back to log_text', job.id)
        job.log_text = log_text
        job.log_uri = ''
        job.log_size_bytes = None
        job.log_stored_at = None
    job.save(update_fields=['log_text', 'log_uri', 'log_size_bytes', 'log_stored_at'])
    return 200, None


@router.post(
    '/runner/jobs/{job_id}/heartbeat/', response={200: None, 404: None}, auth=RunnerTokenAuth()
)
def heartbeat_job(request, job_id: int):
    try:
        job = RunJob.objects.get(id=job_id, project=request.auth.project)
    except RunJob.DoesNotExist:
        return 404, None
    now = timezone.now()
    # Conditional, not unconditional: only a RUNNING job holds a lease. The old
    # unconditional save let a dark runner's heartbeat thread resurrect the lease of
    # a job the reaper had already requeued (or renew a finished one) — the 409 tells
    # it the job is lost. The runner's heartbeat loop ignores response codes, which
    # is the correct graceful handling here: no renewal is the whole point.
    renewed = RunJob.objects.filter(id=job.id, status=RunJob.Status.RUNNING).update(
        heartbeat_at=now, lease_expires_at=now + timedelta(minutes=30), updated_at=now
    )
    if not renewed:
        raise HttpError(
            409,
            'This job’s lease expired and it was requeued — stop working on it.',
        )
    # THE WHOLE BATCH, not just this job: the claim stamps a 30-min lease on every job
    # of a batch, but the runner heartbeats only the first — so siblings of any batch
    # longer than 30 min expired mid-run, the reaper requeued their tickets and reset
    # the still-live parent Run, and a second claim raced the first. Renewing every
    # RUNNING sibling here protects old runners with no client change. Conditional on
    # RUNNING, so a completed/reaped sibling never gets a lease back.
    if job.run_id:
        RunJob.objects.filter(run_id=job.run_id, status=RunJob.Status.RUNNING).exclude(
            id=job.id
        ).update(heartbeat_at=now, lease_expires_at=now + timedelta(minutes=30), updated_at=now)
    return 200, None
