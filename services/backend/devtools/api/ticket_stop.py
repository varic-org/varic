"""Stop a running ticket, and the runner's question about its own jobs.

`router` IS api.py's router, so these routes register on import. See
`devtools/ticket_stop.py` for what a stop is and how it ends.
"""

from django.utils import timezone
from ninja.errors import HttpError

from .. import api, ticket_stop
from ..api import RunnerTokenAuth
from ..models import DevToolsTicket, RunJob
from ..schemas import StopRequestsOut, TicketRow

router = api.router

_MAX_JOBS = 200


@router.post('/tickets/{ticket_id}/stop/', response=TicketRow)
def stop_ticket(request, ticket_id: str, project_id: int):
    """Stop a queued or running ticket. A running one stays `in_progress` with
    `stop_requested` until its runner reports the model CLI gone."""
    project = api.get_project_or_404(request, project_id)
    api._validate_id(ticket_id, 'ticket_id')
    try:
        ticket = DevToolsTicket.objects.get(id=ticket_id, owner=project.owner, project=project)
    except DevToolsTicket.DoesNotExist:
        raise HttpError(404, 'Ticket not found') from None
    if not ticket_stop.request_stop(ticket, timezone.now()):
        raise HttpError(409, f'This ticket is {ticket.status}, not running.')
    ticket.refresh_from_db()
    return api._ticket_to_row(ticket)


@router.get('/runner/jobs/stop-requests/', response=StopRequestsOut, auth=RunnerTokenAuth())
def stop_requests(request, jobs: str = ''):
    """Which of `jobs` (comma-separated ids the runner is working on) it should stop: the
    ones somebody asked to stop, and the ones that no longer exist for this project (their
    ticket was deleted). Read-only, so it can be asked every few seconds."""
    try:
        asked = [int(j) for j in jobs.split(',') if j.strip()][:_MAX_JOBS]
    except ValueError:
        raise HttpError(400, '`jobs` is a comma-separated list of job ids.') from None
    known = dict(
        RunJob.objects.filter(id__in=asked, project=request.auth.project).values_list(
            'id', 'cancel_requested'
        )
    )
    running = set(
        RunJob.objects.filter(id__in=list(known), status=RunJob.Status.RUNNING).values_list(
            'id', flat=True
        )
    )
    stop = [j for j in asked if j not in known or (known[j] and j in running)]
    return {'stop': stop}
