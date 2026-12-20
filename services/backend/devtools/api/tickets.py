"""Ticket CRUD, run and stream assignment.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

import re

from django.db import transaction
from django.utils import timezone
from ninja.errors import HttpError

from .. import api, branch_truth, conversation_access, local_box, ticket_stop
from ..credresolve import github_token_for
from ..models import DevToolsTicket, RunJob, RunSession
from ..schemas import (
    AssignStreamRequest,
    NewTicketForm,
    RunStatusOut,
    TicketContentUpdate,
    TicketRow,
    TicketStatusPatch,
)
from ..slugs import repo_path

router = api.router


# Guard 2: authoring-time file-path validation. Catches tickets that reference a path
# that doesn't exist in the repo (the GE-135 bug) at creation, with the closest real
# path. Best-effort — silently skips if the repo file list can't be fetched.
_repo_tree_cache: dict = {}  # (project_id, branch) -> (fetched_at_epoch, set[str])


def _repo_file_set(project):
    """Best-effort set of file paths in the project's repo via the GitHub trees API,
    using the project's stored token. Cached 5 min. None if unavailable."""
    import time

    token = github_token_for(project)
    if token is None or not project.github_repo:
        return None
    branch = branch_truth.of(project)
    if not branch:
        return None
    key = (project.id, branch)
    hit = _repo_tree_cache.get(key)
    if hit and (time.time() - hit[0]) < 300:
        return hit[1]
    import requests

    repo = repo_path(project.github_repo)
    try:
        resp = requests.get(
            f'https://api.github.com/repos/{repo}/git/trees/{branch}?recursive=1',
            headers={
                'Authorization': f'Bearer {token}',
                'Accept': 'application/vnd.github+json',
            },
            timeout=10,
        )
        if resp.status_code != 200:
            return None
        files = {it['path'] for it in resp.json().get('tree', []) if it.get('type') == 'blob'}
    except Exception:
        return None
    _repo_tree_cache[key] = (time.time(), files)
    return files


def _path_warning(project, *texts) -> str:
    """One-line '⚠ path check' warning if any referenced file path isn't in the repo
    (with the closest match). '' when all paths resolve or the repo list is unavailable."""
    files = api._repo_file_set(project)
    if not files:
        return ''
    by_base: dict = {}
    for f in files:
        by_base.setdefault(f.rsplit('/', 1)[-1], []).append(f)
    blob = '\n'.join(t or '' for t in texts)
    warns = []
    for c in sorted(set(re.findall(r'[\w.-]*/[\w./-]*\.(?:tsx?|py|json|css)', blob))):
        norm = c.lstrip('./')
        if norm in files:
            continue
        matches = by_base.get(norm.rsplit('/', 1)[-1], [])
        warns.append(
            f'`{c}` not found — did you mean `{matches[0]}`?'
            if matches
            else f'`{c}` not found in the repo'
        )
    return ('⚠ path check: ' + '; '.join(warns)) if warns else ''


def _augment_notes(project, notes: str, what_to_do: str, acceptance_criteria: list) -> str:
    warn = api._path_warning(project, what_to_do, '\n'.join(acceptance_criteria or []))
    if not warn:
        return notes
    return f'{notes}\n\n{warn}'.strip() if notes else warn


# ── Endpoints ─────────────────────────────────────────────────────────────────


@router.get('/tickets/', response=list[TicketRow])
def list_tickets(request, project_id: int, status: str | None = None, light: bool = False):
    """`light` leaves `raw_markdown` empty: a board that polls needs every other field
    and none of the bodies rendered twice."""
    project = api.get_project_or_404(request, project_id)
    qs = DevToolsTicket.objects.filter(owner=project.owner, project=project).annotate(
        latest_pr_url=api._latest_pr_urls()
    )
    if status:
        qs = qs.filter(status=status)
    tickets = list(qs.select_related('project'))
    facts = api.api_delivery.run_facts(tickets)
    rows = [api._ticket_to_row(t, facts) for t in tickets]
    if light:
        for row in rows:
            row.raw_markdown = ''
    return rows


@router.post('/tickets/', response=TicketRow)
def create_ticket(request, form: NewTicketForm, project_id: int):
    project = api.get_project_or_404(request, project_id)
    notes = api._notes_with_guardrail(
        api._augment_notes(project, form.notes, form.what_to_do, form.acceptance_criteria),
        form.what_to_do,
        form.acceptance_criteria,
    )
    # Streams: the manual board path stamps the active stream so the ticket lands on
    # that stream's board + runs on its branch. None / unknown ⇒ General.
    stream = api._resolve_stream(project, form.stream_id)
    # F16: when NO stream was given explicitly but the ticket was created FROM a stream-scoped
    # conversation, inherit that conversation's stream (parity with /tickets/batch/) so a
    # chat-created single ticket never silently lands in General and runs classic.
    if stream is None and form.stream_id is None and form.conversation_id:
        _conv = conversation_access.source_conversation(project, form.conversation_id, request.user)
        if _conv is not None:
            # Shipped-stream guard: never inherit a CLOSED stream (dead lane) — block.
            api._assert_conversation_writable(_conv)
            stream = _conv.stream
    api._assert_prereqs_same_lane(project, form.prerequisites, stream.id if stream else None)
    if form.id is not None:
        # Caller supplied their own ID — validate and insert directly, no
        # locking needed since duplicate protection is handled by the DB PK
        # constraint and the explicit existence check below.
        api._validate_id(form.id, 'ticket id')
        if DevToolsTicket.objects.filter(id=form.id, project=project).exists():
            raise HttpError(400, f'Ticket {form.id} already exists')
        ticket = DevToolsTicket.objects.create(
            id=form.id,
            type=form.type,
            status='ready',
            prerequisites=form.prerequisites,
            what_to_do=form.what_to_do,
            acceptance_criteria=form.acceptance_criteria,
            notes=notes,
            conversation_id=form.conversation_id,
            owner=project.owner,
            project=project,
            stream=stream,
        )
        return api._ticket_to_row(ticket)

    # Auto-generate the ID off the lane's counter row (§2.1). The counter IS the
    # lock — no agent row to serialise on, and no lane-membership check to make:
    # _resolve_stream already validated the stream, and General needs nothing.
    with transaction.atomic():
        ticket = api._create_ticket_with_unique_id(
            project,
            stream,
            type=form.type,
            status='ready',
            prerequisites=form.prerequisites,
            what_to_do=form.what_to_do,
            acceptance_criteria=form.acceptance_criteria,
            notes=notes,
            conversation_id=form.conversation_id,
        )
    return api._ticket_to_row(ticket)


@router.patch('/tickets/{ticket_id}/', response=TicketRow)
def patch_ticket_status(request, ticket_id: str, data: TicketStatusPatch, project_id: int):
    project = api.get_project_or_404(request, project_id)
    api._validate_id(ticket_id, 'ticket_id')
    try:
        ticket = DevToolsTicket.objects.get(id=ticket_id, owner=project.owner, project=project)
    except DevToolsTicket.DoesNotExist:
        raise HttpError(404, 'Ticket not found')
    if ticket.status != data.current_status:
        raise HttpError(409, f'Ticket status was not {data.current_status}')
    if not DevToolsTicket.is_legal_transition(ticket.status, data.new_status):
        raise HttpError(409, f'Illegal transition: {ticket.status} → {data.new_status}')
    if data.new_status == 'queued':
        api._assert_run_allowed(project)  # D2 run gate (covers 'run all')
        ticket.requested_by = request.user
    ticket.status = data.new_status
    if data.new_status == 'in_progress':
        ticket.started_at = timezone.now()
    # Reset (→ ready) clears any stale block reason so it doesn't linger after retry.
    if data.new_status == 'ready':
        ticket.last_run_note = ''
        ticket.review_note = ''
    ticket.save()
    return api._ticket_to_row(ticket)


@router.put('/tickets/{ticket_id}/', response=TicketRow)
def update_ticket_content(request, ticket_id: str, data: TicketContentUpdate, project_id: int):
    project = api.get_project_or_404(request, project_id)
    api._validate_id(ticket_id, 'ticket_id')
    try:
        ticket = DevToolsTicket.objects.get(id=ticket_id, owner=project.owner, project=project)
    except DevToolsTicket.DoesNotExist:
        raise HttpError(404, 'Ticket not found')
    if ticket.status in ('in_progress', 'done'):
        raise HttpError(400, 'In-progress or completed tickets cannot be edited')
    # Edited prerequisites must stay in the ticket's own lane (same-lane invariant) — the
    # edit modal is a full write-path and would otherwise bypass the create-time guard.
    api._assert_prereqs_same_lane(project, data.prerequisites, ticket.stream_id)
    ticket.what_to_do = data.what_to_do
    ticket.acceptance_criteria = data.acceptance_criteria
    ticket.notes = data.notes
    ticket.prerequisites = data.prerequisites
    if data.runner_branch is not None:
        ticket.runner_branch = data.runner_branch
    if data.type is not None:
        ticket.type = data.type
    if data.status is not None:
        if not DevToolsTicket.is_legal_transition(ticket.status, data.status):
            raise HttpError(409, f'Illegal transition: {ticket.status} → {data.status}')
        if data.status == 'queued':
            api._assert_run_allowed(project)  # D2 run gate (third run-creation path — edit modal)
            ticket.requested_by = request.user
        ticket.status = data.status
        if data.status == 'in_progress':
            ticket.started_at = timezone.now()
    ticket.save()
    return api._ticket_to_row(ticket)


@router.delete('/tickets/{ticket_id}/', response={204: None})
def delete_ticket(request, ticket_id: str, project_id: int):
    project = api.get_project_or_404(request, project_id)
    api._validate_id(ticket_id, 'ticket_id')
    try:
        ticket = DevToolsTicket.objects.get(id=ticket_id, owner=project.owner, project=project)
    except DevToolsTicket.DoesNotExist:
        raise HttpError(404, 'Ticket not found')
    # Mid-run: its run is ended with it and the runner is told (`ticket_stop`).
    ticket_stop.delete_ticket(ticket, timezone.now())
    return 204, None


def _assert_run_allowed(project) -> None:
    """D2 run gate. When CREDENTIAL_RUN_GATE_ENFORCED is on, a run may only start if
    the project's credentials are valid (_credentials_valid: github + every provider
    the resolved harness needs). When off,
    runs fall back to the ambient server credentials — the cutover escape hatch. Defined
    here so it gates every UI run-creation path (run_ticket + the ready→queued status
    patch used by 'run all').

    M2 note: prod runs this gate ON (CREDENTIAL_RUN_GATE_ENFORCED=True via env). The
    code default stays False (settings.py) ONLY because flipping it would trip the
    startup ImproperlyConfigured guard whenever CREDENTIAL_ENCRYPTION_KEY is unset (local
    dev / CI). What actually prevents a creds-less project from doing run work is the
    claim-path gate in next_job/next_job_v2 (a ticket can reach 'queued' by non-UI paths
    that never hit this assert); the runner-side M2 hardening (no silent varic push/PR
    fallback) is the push-layer backstop. This assert is the front-door UI equivalent."""
    # Before the gate, on every deployment: a project whose AI is nothing, or whose ticket
    # roles name a model on its own server, has nothing a ticket run can run on (R577).
    if refused := api._ticket_refusal(project):
        raise HttpError(409, refused)
    if not api._run_gate_enforced(project):
        return
    if not api._credentials_valid(project):
        status = api._credential_status_out(project)
        detail = f' ({status.last_validation_error})' if status.last_validation_error else ''
        if local_box.runs_here(project):
            # Nothing is pushed from here, so GitHub is not part of the answer.
            raise HttpError(
                403,
                'Run blocked: connect the model access this project uses first, in '
                'Settings → AI providers, then try again.' + detail,
            )
        raise HttpError(
            403,
            'Run blocked: this project needs a valid GitHub token plus a credential '
            'for every model provider its harness uses. '
            'Set them in the project Credentials panel, then try again.' + detail,
        )


@router.post('/tickets/{ticket_id}/run/', response=TicketRow)
def run_ticket(request, ticket_id: str, project_id: int):
    project = api.get_project_or_404(request, project_id)
    api._validate_id(ticket_id, 'ticket_id')
    try:
        ticket = DevToolsTicket.objects.get(id=ticket_id, owner=project.owner, project=project)
    except DevToolsTicket.DoesNotExist:
        raise HttpError(404, 'Ticket not found')
    if ticket.status not in ('ready', 'blocked'):
        raise HttpError(409, f'Ticket is already {ticket.status}')
    api._assert_run_allowed(project)  # D2 run gate
    ticket.status = 'queued'
    ticket.requested_by = request.user
    ticket.save(update_fields=['status', 'requested_by'])
    return api._ticket_to_row(ticket)


@router.post('/tickets/{ticket_id}/assign-stream/', response=TicketRow)
def assign_ticket_stream(request, ticket_id: str, payload: AssignStreamRequest, project_id: int):
    project = api.get_project_or_404(request, project_id)
    api._validate_id(ticket_id, 'ticket_id')
    try:
        ticket = DevToolsTicket.objects.get(id=ticket_id, owner=project.owner, project=project)
    except DevToolsTicket.DoesNotExist:
        raise HttpError(404, 'Ticket not found')
    new_stream = (
        None
        if payload.stream_id is None
        else api.get_stream_or_404(request, project, payload.stream_id)
    )
    # Shipped-stream guard: get_stream_or_404 resolves CLOSED streams too, so reassigning a
    # ticket onto a shipped lane would bind it raw to a lane the claim path (status=ACTIVE)
    # never picks up — the exact dead-lane this feature kills. Block it.
    if new_stream is not None and new_stream.status == RunSession.Status.CLOSED:
        raise HttpError(409, api._STREAM_NEW_CHAT_DETAIL)
    new_lane = new_stream.id if new_stream else None

    # (a) This ticket's own prerequisites must all be in the NEW lane.
    api._assert_prereqs_same_lane(project, ticket.prerequisites, new_lane)

    # (b) Any OTHER ticket that lists THIS ticket as a prerequisite must be in the NEW lane
    # too — moving would orphan a dependent across lanes.
    dependents = [
        d
        for d in DevToolsTicket.objects.filter(project=project)
        .exclude(id=ticket.id)
        .only('id', 'stream_id', 'prerequisites')
        if ticket_id in (d.prerequisites or []) and d.stream_id != new_lane
    ]
    if dependents:
        want = api._lane_label(new_lane)
        detail = ', '.join(f'{d.id} (in {api._lane_label(d.stream_id)})' for d in dependents)
        raise HttpError(
            422,
            f'Cannot move {ticket_id} to {want}: dependent ticket(s) {detail} '
            f'would be orphaned across lanes. Move them together or detach the '
            f'prerequisite first.',
        )

    ticket.stream = new_stream
    ticket.save(update_fields=['stream'])
    return api._ticket_to_row(ticket)


@router.get('/tickets/{ticket_id}/run-status/', response=RunStatusOut)
def get_run_status(request, ticket_id: str, project_id: int):
    project = api.get_project_or_404(request, project_id)
    api._validate_id(ticket_id, 'ticket_id')
    try:
        ticket = DevToolsTicket.objects.get(id=ticket_id, owner=project.owner, project=project)
    except DevToolsTicket.DoesNotExist:
        raise HttpError(404, 'Ticket not found')
    job = RunJob.objects.filter(ticket=ticket).order_by('-created_at').first()
    if job is None:
        raise HttpError(404, 'No run job found')
    return RunStatusOut(
        id=job.id,
        status=job.status,
        completed_at=job.completed_at.isoformat() if job.completed_at else None,
        injected_context=job.injected_context or {},
    )
