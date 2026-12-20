"""Whether a finished ticket's work reached GitHub, and delivering it again.

`router` IS api.py's router, so the route registers on import. Shared names are reached as
`api.<name>`, like every other module in this family.

The runner moves a ticket to `done` when the work is committed, then pushes. A push that is
refused fails the JOB (`error_kind='delivery'`) and leaves the ticket `done`: the work is
done, it is not delivered, and until this module nothing on the ticket said so.

A retry never runs the model. It is a third merge-op beside sync and ship (`deliver`): the
runner pushes the workstream's branch and opens its pull request, and the outcome settles
the jobs that failed on delivery. A workstream is one branch and one pull request, so the
unit of a retry is the workstream, whichever ticket it was pressed on. The same op can push
the branch under a different name (`api/deliver_as.py`).
"""

from typing import NamedTuple

from django.db import transaction
from django.db.models import Exists, Max, OuterRef
from ninja.errors import HttpError

from .. import agents_chatgpt, api, branch_naming, issue_key_rule, model_catalog_gen, trackers
from ..models import DevToolsTicket, Run, RunJob, RunSession
from ..schemas import TicketRow

router = api.router

DELIVERY = 'delivery'
#: A runner that knows the `deliver` merge-op says so; one that does not is never handed it.
DELIVER_CAP = 'deliver'
#: ...and one that can push the branch under a different name says that too; one that
#: cannot would push the refused name again.
DELIVER_AS_CAP = 'deliver-as'
PATTERN_NOT_SAVED = 'The naming pattern wasn’t saved because it’s no longer valid.'
TOO_OLD = (
    'The copy of Varic that delivers this project’s work is too old to push under a '
    'different name. Update Varic, then try again.'
)
_NOTE_MAX = 300
#: The runner's kinds (`runner/push_failure.KINDS`). Anything else a runner sends is 'other'.
KINDS = (
    'branch_refused',
    'commit_refused',
    'push_refused',
    'name_taken',
    'auth',
    'network',
    'pull_request',
    'other',
)
#: The kinds where GitHub (or this computer) refused the NAME that was tried.
REFUSED = ('branch_refused', 'push_refused', 'name_taken')
SERVER_TEXT_MAX = 2000
_BUSY = (
    RunSession.MergeState.SYNCING,
    RunSession.MergeState.SHIPPING,
    RunSession.MergeState.DELIVERING,
)


class Facts(NamedTuple):
    state: str = ''
    note: str = ''
    cost_basis: str = ''
    #: 'failed' only (`TicketRow.delivery_*`): why GitHub refused, its words, the name that
    #: push used, and the name a queued rename is pushing as.
    kind: str = ''
    server_text: str = ''
    tried_name: str = ''
    pending_name: str = ''


def _undelivered(job) -> bool:
    return job['status'] == RunJob.Status.FAILED and job['error_kind'] == DELIVERY


def run_facts(tickets) -> dict:
    """`{ticket id: Facts}` from each ticket's latest job, for a whole board in four
    queries.

    A delivery failure is over once a LATER job on the same workstream finished: that run
    pushed the same branch, with this ticket's commits on it."""
    by_id = {t.id: t for t in tickets}
    latest = {}
    running = set()
    jobs = RunJob.objects.filter(
        ticket_id__in=by_id,
        status__in=(RunJob.Status.RUNNING, RunJob.Status.DONE, RunJob.Status.FAILED),
    ).order_by('id')
    for job in jobs.values(
        'id',
        'ticket_id',
        'status',
        'error_kind',
        'error_message',
        'pr_url',
        'pr_note',
        'run__harness_config',
        'delivery_failure_kind',
        'delivery_server_text',
        'delivery_tried_name',
    ):
        if job['status'] == RunJob.Status.RUNNING:
            running.add(job['ticket_id'])
        else:
            latest[job['ticket_id']] = job
    streams = {by_id[tid].stream_id for tid, job in latest.items() if _undelivered(job)}
    streams.discard(None)
    delivered_since = dict(
        RunJob.objects.filter(ticket__stream_id__in=streams, status=RunJob.Status.DONE)
        .values_list('ticket__stream_id')
        .annotate(Max('id'))
    )
    branches = {
        sid: (branch, renaming if state == RunSession.MergeState.DELIVERING else '')
        for sid, branch, state, renaming in RunSession.objects.filter(id__in=streams).values_list(
            'id', 'base_branch', 'merge_state', 'deliver_as'
        )
    }
    on_plan = {}
    facts = {}
    for tid, job in latest.items():
        ticket = by_id[tid]
        state = note = ''
        failure = {}
        if _undelivered(job):
            if delivered_since.get(ticket.stream_id, 0) > job['id']:
                state = 'delivered'
            else:
                state = 'failed'
                note = ' '.join((job['error_message'] or '').split())[:_NOTE_MAX]
                branch, pending = branches.get(ticket.stream_id, ('', ''))
                failure = {
                    'kind': job['delivery_failure_kind'],
                    'server_text': job['delivery_server_text'],
                    'tried_name': job['delivery_tried_name']
                    or (branch if job['delivery_failure_kind'] in ('', *REFUSED) else ''),
                    'pending_name': pending,
                }
        elif job['status'] == RunJob.Status.DONE and job['pr_url']:
            state, note = 'delivered', job['pr_note']
        # A plan is per vendor: Claude's subscription (`model_access`) and a ChatGPT sign-in
        # on this computer. A run on any other vendor's model was billed to its key, per use.
        model = (job['run__harness_config'] or {}).get('worker_model') or ''
        vendor = model_catalog_gen.provider_for(model)
        if (ticket.project_id, vendor) not in on_plan:
            on_plan[ticket.project_id, vendor] = _on_plan(ticket.project, vendor)
        plan = on_plan[ticket.project_id, vendor]
        facts[tid] = Facts(state, note, 'plan' if plan else 'spend', **failure)
    for tid in running:
        # Committed, and its run has not pushed yet: whatever an earlier run said is over.
        if by_id[tid].status == 'done':
            facts[tid] = Facts('pending', cost_basis=facts.get(tid, Facts()).cost_basis)
    return facts


def _on_plan(project, vendor) -> bool:
    """Whether runs of `vendor` on this project spend a personal plan (`providers.PERSONAL`):
    Claude's subscription, a ChatGPT sign-in -- both on this computer only."""
    if vendor == 'anthropic':
        return api._spends_subscription(project)
    return vendor == 'openai' and agents_chatgpt.spends(project)


def undelivered(stream) -> list:
    """The stream's finished tickets whose work is not on GitHub, oldest first."""
    done = DevToolsTicket.objects.filter(stream=stream, status='done')
    tickets = list(done.select_related('project').order_by('created_at', 'id'))
    facts = run_facts(tickets)
    return [t for t in tickets if facts.get(t.id, Facts()).state == 'failed']


def named_tickets(stream) -> list:
    """The tickets whose requesters the pull request about to open names: the undelivered ones
    on a retry, every ticket of a workstream that ships its own branch, none on a sync."""
    if stream.merge_state == RunSession.MergeState.DELIVERING:
        return undelivered(stream)
    if stream.merge_state != RunSession.MergeState.SHIPPING or not stream.user_owned_branch:
        return []
    return list(stream.tickets.select_related('requested_by').order_by('created_at', 'id'))


def failed_delivery(request, ticket_id: str, project_id: int):
    """`(project, ticket, stream)` for a ticket whose delivery failed and can be sent again,
    or the refusal in words."""
    project = api.get_project_or_404(request, project_id)
    try:
        ticket = DevToolsTicket.objects.get(id=ticket_id, owner=project.owner, project=project)
    except DevToolsTicket.DoesNotExist:
        raise HttpError(404, 'Ticket not found') from None
    if run_facts([ticket]).get(ticket.id, Facts()).state != 'failed':
        raise HttpError(409, 'This ticket has no failed delivery to retry.')
    stream = ticket.stream
    if stream is None or stream.auto_close:
        raise HttpError(
            409,
            'Only a ticket in a workstream can be delivered again without re-running it. '
            'Run this ticket again to deliver it.',
        )
    return project, ticket, stream


def queue(stream, name: str = '', template: str = '') -> None:
    """Hand the workstream's delivery to the runner (under `name` when it is not the
    branch's own), or refuse: one merge-op at a time."""
    queued = RunSession.objects.filter(id=stream.id).exclude(merge_state__in=_BUSY)
    if name:
        # The same UPDATE refuses a rename over a ticket run that started after the check
        # (`deliver_as._held`); the claim never starts one while this one is queued.
        queued = queued.exclude(
            Exists(
                RunJob.objects.filter(
                    ticket__stream=OuterRef('pk'),
                    status__in=(RunJob.Status.QUEUED, RunJob.Status.RUNNING),
                )
            )
        )
    if not queued.update(
        merge_state=RunSession.MergeState.DELIVERING,
        merge_lease_expires_at=None,
        deliver_as=name,
        deliver_as_template=template,
        merge_note='',  # an earlier op's note would read as this delivery's
    ):
        raise HttpError(409, 'A merge operation is already in progress for this workstream')


@router.post('/tickets/{ticket_id}/retry-delivery/', response=TicketRow)
def retry_delivery(request, ticket_id: str, project_id: int):
    """Push a finished ticket's work again and open its pull request. No model runs."""
    _, ticket, stream = failed_delivery(request, ticket_id, project_id)
    queue(stream)
    return api._ticket_to_row(ticket)


def claim_fields(stream) -> dict:
    """What the runner needs beyond the branch to deliver: the tickets the pull request
    names (every undelivered one), how this workstream delivers, and the name to push
    under when it is not the branch's own."""
    tickets = undelivered(stream)
    return {
        'delivery_mode': stream.delivery_mode or stream.project.delivery_mode or 'pr',
        'ticket_ids': [t.id for t in tickets],
        'ticket_titles': [api._ticket_title(t) for t in tickets],
        'pr_title': api._claimed_pr_title(stream.project, tickets, []),
        'deliver_as': stream.deliver_as,
    }


def withhold_from_old_runner(stream) -> None:
    """A runner without `deliver-as` asked for a rename it would push under the refused
    name. It gets nothing; the rename waits for a runner that can do it (a project may have
    several), and the workstream says why it is waiting. Settling clears the sentence."""
    if stream.merge_note != TOO_OLD:
        stream.merge_note = TOO_OLD
        stream.save(update_fields=['merge_note'])


def record_result(stream_id: int, data) -> None:
    """A `deliver` result, applied under a row lock so the pending rename, the merge state
    and the branch change together. Settled only when it answers the op now pending: its
    echoed `deliver_as` matches (None = a runner from before the echo, taken as it always
    was). A late `delivered` for the branch the workstream already has still delivers the
    jobs; any other result for another claim is dropped and changes nothing."""
    with transaction.atomic():
        stream = RunSession.objects.select_for_update().get(id=stream_id)
        delivering = stream.merge_state == RunSession.MergeState.DELIVERING
        ours = data.deliver_as is None or data.deliver_as == stream.deliver_as
        if delivering and ours:
            settle(stream, data)
            stream.merge_state = RunSession.MergeState.IDLE
            stream.merge_lease_expires_at = None
            stream.save(update_fields=['merge_state', 'merge_lease_expires_at'])
        elif data.outcome == 'delivered' and data.delivered_as == stream.base_branch:
            _deliver_jobs(stream, data)
        else:
            api.logger.info(
                '[devtools] stream %s: dropped a deliver result for %r (pending %r, %s)',
                stream.id,
                data.deliver_as,
                stream.deliver_as,
                stream.merge_state,
            )


def settle(stream, data) -> None:
    """A `deliver` op came back. Pushed under the new name (`delivered_as`, even when the pull
    request then failed): the workstream and its tickets take that name, and the project the
    pattern if one was ticked -- GitHub holds the work there now, so Retry delivery opens the
    pull request from it. Delivered: the jobs that failed on delivery are done, with the pull
    request. Failed: they stay failed with the new reason, GitHub's words and -- only when
    the NAME was refused -- the name tried; nothing is renamed and no pattern is saved.

    Called by `record_result`, inside its lock."""
    from .runner_jobs import _redact_error_secrets

    jobs = RunJob.objects.filter(ticket__in=undelivered(stream), error_kind=DELIVERY)
    renamed, template = stream.deliver_as, stream.deliver_as_template
    tried = renamed or stream.base_branch
    stream.deliver_as = stream.deliver_as_template = ''
    fields = ['deliver_as', 'deliver_as_template']
    if stream.merge_note == TOO_OLD:
        stream.merge_note = ''
        fields.append('merge_note')
    if renamed and data.delivered_as == renamed:
        DevToolsTicket.objects.filter(stream=stream, runner_branch=stream.base_branch).update(
            runner_branch=renamed
        )
        stream.base_branch, stream.merge_note = renamed, ''
        fields += ['base_branch', 'merge_note']
        if template and not _save_pattern(stream.project, template):
            stream.merge_note = PATTERN_NOT_SAVED
        elif template:
            # The name GitHub took carries a key: Naming suggests requiring one from now on.
            issue_key_rule.note_refusal(stream.project, 'branch_refused', renamed)
    stream.save(update_fields=list(dict.fromkeys(fields)))
    if data.outcome != 'delivered':
        kind = data.failure_kind if data.failure_kind in KINDS else 'other'
        kind = kind if data.failure_kind else ''
        reason = _redact_error_secrets(data.note or 'delivery failed again', stream.project)
        jobs.update(
            error_message=reason,
            delivery_failure_kind=kind,
            delivery_server_text=_redact_error_secrets(data.server_text, stream.project)[
                :SERVER_TEXT_MAX
            ],
            delivery_tried_name=tried if kind in REFUSED else '',
        )
        Run.objects.filter(jobs__in=jobs, error_kind=DELIVERY).update(error_message=reason)
        issue_key_rule.note_refusal(stream.project, kind, data.server_text)
        return
    _deliver_jobs(stream, data)


def _deliver_jobs(stream, data) -> None:
    """The jobs that failed on delivery are done, with the pull request."""
    from .runner_jobs import _redact_error_secrets

    jobs = RunJob.objects.filter(ticket__in=undelivered(stream), error_kind=DELIVERY)
    run_ids = list(jobs.values_list('run_id', flat=True))
    jobs.update(
        status=RunJob.Status.DONE,
        error_kind='',
        error_message='',
        pr_url=data.pr_url or '',
        pr_note=_redact_error_secrets(data.pr_note, stream.project)[:_NOTE_MAX],
    )
    for run in Run.objects.filter(id__in=run_ids, error_kind=DELIVERY):
        if not run.jobs.filter(status=RunJob.Status.FAILED).exists():
            run.status, run.error_kind, run.error_message = Run.Status.DONE, '', ''
            run.pr_url = data.pr_url or run.pr_url
            run.save(update_fields=['status', 'error_kind', 'error_message', 'pr_url'])
    trackers.after_pr(stream.id, data.pr_url)


def _save_pattern(project, template: str) -> bool:
    """The pattern the person ticked, through Settings › Naming's own validator. It was
    checked when they pressed the button; one that stopped being valid since is left unsaved
    (False) rather than failing a delivery that already happened."""
    workspace = project.workspace
    try:
        workspace.branch_template = branch_naming.validate_branch_template(template)
    except branch_naming.InvalidTemplateError:
        return False
    workspace.save(update_fields=['branch_template'])
    return True


def unmerged_prs(stream) -> str:
    """The sentence a local-only ship adds about the pull requests this workstream's runs
    opened: the ship moved a branch in a folder, so nothing merged them."""
    urls = sorted(
        set(
            RunJob.objects.filter(ticket__stream=stream)
            .exclude(pr_url='')
            .values_list('pr_url', flat=True)
        )
    )
    if not urls:
        return ''
    if len(urls) == 1:
        return f' Pull request {urls[0]} was not merged by this ship.'
    return f' Pull requests {", ".join(urls)} were not merged by this ship.'
