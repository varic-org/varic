"""Whether a finished ticket's work reached GitHub, and delivering it again.

`router` IS api.py's router, so the route registers on import. Shared names are reached as
`api.<name>`, like every other module in this family.

The runner moves a ticket to `done` when the work is committed, then pushes. A push that is
refused fails the JOB (`error_kind='delivery'`) and leaves the ticket `done`: the work is
done, it is not delivered, and until this module nothing on the ticket said so.

A retry never runs the model. It is a third merge-op beside sync and ship (`deliver`): the
runner pushes the workstream's branch and opens its pull request, and the outcome settles
the jobs that failed on delivery. A workstream is one branch and one pull request, so the
unit of a retry is the workstream, whichever ticket it was pressed on.
"""

from django.db.models import Max
from ninja.errors import HttpError

from .. import agents_chatgpt, api, model_catalog_gen
from ..models import DevToolsTicket, Run, RunJob, RunSession
from ..schemas import TicketRow

router = api.router

DELIVERY = 'delivery'
#: A runner that knows the `deliver` merge-op says so; one that does not is never handed it.
DELIVER_CAP = 'deliver'
_NOTE_MAX = 300
_BUSY = (
    RunSession.MergeState.SYNCING,
    RunSession.MergeState.SHIPPING,
    RunSession.MergeState.DELIVERING,
)


def _undelivered(job) -> bool:
    return job['status'] == RunJob.Status.FAILED and job['error_kind'] == DELIVERY


def run_facts(tickets) -> dict:
    """`{ticket id: (delivery_state, delivery_note, cost_basis)}` from each ticket's latest
    finished job, for a whole board in three queries.

    A delivery failure is over once a LATER job on the same workstream finished: that run
    pushed the same branch, with this ticket's commits on it."""
    by_id = {t.id: t for t in tickets}
    latest = {}
    jobs = RunJob.objects.filter(
        ticket_id__in=by_id, status__in=(RunJob.Status.DONE, RunJob.Status.FAILED)
    ).order_by('id')
    for job in jobs.values(
        'id', 'ticket_id', 'status', 'error_kind', 'error_message', 'pr_url', 'run__harness_config'
    ):
        latest[job['ticket_id']] = job
    streams = {by_id[tid].stream_id for tid, job in latest.items() if _undelivered(job)}
    streams.discard(None)
    delivered_since = dict(
        RunJob.objects.filter(ticket__stream_id__in=streams, status=RunJob.Status.DONE)
        .values_list('ticket__stream_id')
        .annotate(Max('id'))
    )
    on_plan = {}
    facts = {}
    for tid, job in latest.items():
        ticket = by_id[tid]
        state = note = ''
        if _undelivered(job):
            if delivered_since.get(ticket.stream_id, 0) > job['id']:
                state = 'delivered'
            else:
                state = 'failed'
                note = ' '.join((job['error_message'] or '').split())[:_NOTE_MAX]
        elif job['status'] == RunJob.Status.DONE and job['pr_url']:
            state = 'delivered'
        # A plan is per vendor: Claude's subscription (`model_access`) and a ChatGPT sign-in
        # on this computer. A run on any other vendor's model was billed to its key, per use.
        model = (job['run__harness_config'] or {}).get('worker_model') or ''
        vendor = model_catalog_gen.provider_for(model)
        if (ticket.project_id, vendor) not in on_plan:
            on_plan[ticket.project_id, vendor] = _on_plan(ticket.project, vendor)
        plan = on_plan[ticket.project_id, vendor]
        facts[tid] = (state, note, 'plan' if plan else 'spend')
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
    return [t for t in tickets if facts.get(t.id, ('',))[0] == 'failed']


@router.post('/tickets/{ticket_id}/retry-delivery/', response=TicketRow)
def retry_delivery(request, ticket_id: str, project_id: int):
    """Push a finished ticket's work again and open its pull request. No model runs."""
    project = api.get_project_or_404(request, project_id)
    try:
        ticket = DevToolsTicket.objects.get(id=ticket_id, owner=project.owner, project=project)
    except DevToolsTicket.DoesNotExist:
        raise HttpError(404, 'Ticket not found') from None
    if run_facts([ticket]).get(ticket.id, ('',))[0] != 'failed':
        raise HttpError(409, 'This ticket has no failed delivery to retry.')
    stream = ticket.stream
    if stream is None or stream.auto_close:
        raise HttpError(
            409,
            'Only a ticket in a workstream can be delivered again without re-running it. '
            'Run this ticket again to deliver it.',
        )
    queued = RunSession.objects.filter(id=stream.id).exclude(merge_state__in=_BUSY)
    if not queued.update(merge_state=RunSession.MergeState.DELIVERING, merge_lease_expires_at=None):
        raise HttpError(409, 'A merge operation is already in progress for this workstream')
    return api._ticket_to_row(ticket)


def claim_fields(stream) -> dict:
    """What the runner needs beyond the branch to deliver: the tickets the pull request
    names (every undelivered one), and how this workstream delivers."""
    tickets = undelivered(stream)
    return {
        'delivery_mode': stream.delivery_mode or stream.project.delivery_mode or 'pr',
        'ticket_ids': [t.id for t in tickets],
        'ticket_titles': [api._ticket_title(t) for t in tickets],
        'pr_title': api._claimed_pr_title(stream.project, tickets, []),
    }


def settle(stream, data) -> None:
    """A `deliver` op came back. Delivered: the jobs that failed on delivery are done, with
    the pull request. Failed: they stay failed and carry the new reason."""
    jobs = RunJob.objects.filter(ticket__in=undelivered(stream), error_kind=DELIVERY)
    if data.outcome != 'delivered':
        from .runner_jobs import _redact_error_secrets

        reason = _redact_error_secrets(data.note or 'delivery failed again', stream.project)
        jobs.update(error_message=reason)
        Run.objects.filter(jobs__in=jobs, error_kind=DELIVERY).update(error_message=reason)
        return
    run_ids = list(jobs.values_list('run_id', flat=True))
    jobs.update(
        status=RunJob.Status.DONE, error_kind='', error_message='', pr_url=data.pr_url or ''
    )
    for run in Run.objects.filter(id__in=run_ids, error_kind=DELIVERY):
        if not run.jobs.filter(status=RunJob.Status.FAILED).exists():
            run.status, run.error_kind, run.error_message = Run.Status.DONE, '', ''
            run.pr_url = data.pr_url or run.pr_url
            run.save(update_fields=['status', 'error_kind', 'error_message', 'pr_url'])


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
