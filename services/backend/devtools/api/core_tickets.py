"""Ticket rendering for the runner's ticket routes.

`api.py` re-exports everything defined here. Shared
names are read as `api.<name>` - one address per helper, and never a by-value
import, so a test that patches it on `devtools.api` reaches the real call site.
"""

from django.db.models import OuterRef, Subquery

from .. import ticket_stop
from ..models import DevToolsTicket, RunJob
from ..schemas import TicketRow


def _build_raw_markdown(ticket: DevToolsTicket) -> str:
    prereqs = ticket.prerequisites or []
    if prereqs:
        prereqs_block = '\n'.join(f'  - {p}' for p in prereqs)
    else:
        prereqs_block = '  []'

    criteria_lines = '\n'.join(f'- [ ] {c}' for c in (ticket.acceptance_criteria or []))

    return (
        f'---\n'
        f'id: {ticket.id}\n'
        f'agent: {ticket.agent}\n'
        f'type: {ticket.type}\n'
        f'status: {ticket.status}\n'
        f'prerequisites:\n'
        f'{prereqs_block}\n'
        f'---\n'
        f'\n'
        f'## What to do\n'
        f'{ticket.what_to_do}\n'
        f'\n'
        f'## Acceptance criteria\n'
        f'{criteria_lines}\n'
        f'\n'
        f'## Notes\n'
        f'{ticket.notes}'
    )


def _latest_pr_urls():
    """The newest PR a ticket's runs opened, as a subquery."""
    return Subquery(
        RunJob.objects.filter(ticket=OuterRef('pk'))
        .exclude(pr_url='')
        .order_by('-completed_at', '-id')
        .values('pr_url')[:1]
    )


def _ticket_to_row(ticket: DevToolsTicket, facts: dict | None = None) -> TicketRow:
    """`facts` is `delivery.run_facts` for the whole list being served; one ticket asks
    for its own."""
    from . import delivery

    if facts is None:
        facts = delivery.run_facts([ticket])
    fact = facts.get(ticket.id) or delivery.Facts()
    if hasattr(ticket, 'latest_pr_url'):
        pr_url = ticket.latest_pr_url
    else:
        pr_url = (
            ticket.run_jobs.exclude(pr_url='')
            .order_by('-completed_at', '-id')
            .values_list('pr_url', flat=True)
            .first()
        )
    return TicketRow(
        id=ticket.id,
        project_id=ticket.project_id,
        agent=ticket.agent,
        type=ticket.type,
        status=ticket.status,
        prerequisites=ticket.prerequisites or [],
        what_to_do=ticket.what_to_do,
        acceptance_criteria=ticket.acceptance_criteria or [],
        notes=ticket.notes or '',
        raw_markdown=_build_raw_markdown(ticket),
        started_at=ticket.started_at.isoformat() if ticket.started_at else None,
        conversation_id=ticket.conversation_id,
        runner_branch=ticket.runner_branch or '',
        last_cost_usd=ticket.last_cost_usd,
        last_turns=ticket.last_turns,
        last_run_note=ticket.last_run_note or '',
        review_note=ticket.review_note if ticket.status == 'done' else '',
        held_reason=ticket.held_reason if ticket.status == 'queued' else '',
        stop_requested=ticket_stop.stop_requested(ticket),
        pr_url=pr_url or '',
        stream_id=ticket.stream_id,
        domain_tag=ticket.domain_tag or '',
        created_at=ticket.created_at.isoformat() if ticket.created_at else '',
        delivery_state=fact.state,
        delivery_note=fact.note,
        cost_basis=fact.cost_basis,
        delivery_failure_kind=fact.kind,
        delivery_server_text=fact.server_text,
        delivery_tried_name=fact.tried_name,
    )
