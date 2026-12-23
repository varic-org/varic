"""The runner's question about which of its jobs to stop.

`router` IS api.py's router, so these routes register on import. See
`devtools/ticket_stop.py` for what a stop is and how it ends.
"""

from ninja.errors import HttpError

from .. import api
from ..api import RunnerTokenAuth
from ..models import RunJob
from ..schemas import StopRequestsOut

router = api.router

_MAX_JOBS = 200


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
