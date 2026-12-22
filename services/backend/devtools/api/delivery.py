"""Whether a finished ticket's work reached GitHub.

The runner moves a ticket to `done` when the work is committed, then pushes. A push that is
refused fails the JOB (`error_kind='delivery'`) and leaves the ticket `done`: the work is
done, it is not delivered, and the ticket row says so.
"""

from typing import NamedTuple

from django.db.models import Max

from .. import agents_chatgpt, api, model_catalog_gen
from ..models import RunJob, RunSession

DELIVERY = 'delivery'
_NOTE_MAX = 300
#: The runner's kinds (`runner/push_failure.KINDS`). Anything else a runner sends is 'other'.
KINDS = (
    'branch_refused',
    'commit_refused',
    'push_refused',
    'auth',
    'network',
    'pull_request',
    'other',
)
#: The kinds where GitHub (or this computer) refused the NAME that was tried.
REFUSED = ('branch_refused', 'push_refused')
SERVER_TEXT_MAX = 2000


class Facts(NamedTuple):
    state: str = ''
    note: str = ''
    cost_basis: str = ''
    #: 'failed' only (`TicketRow.delivery_*`): why GitHub refused, its words, and the name that
    #: push used.
    kind: str = ''
    server_text: str = ''
    tried_name: str = ''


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
    branches = dict(RunSession.objects.filter(id__in=streams).values_list('id', 'base_branch'))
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
                branch = branches.get(ticket.stream_id, '')
                failure = {
                    'kind': job['delivery_failure_kind'],
                    'server_text': job['delivery_server_text'],
                    'tried_name': job['delivery_tried_name']
                    or (branch if job['delivery_failure_kind'] in ('', *REFUSED) else ''),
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
