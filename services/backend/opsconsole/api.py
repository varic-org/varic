"""Ops console API — a staff-scoped, all-projects, READ-ONLY view over the work plane: runs,
jobs and their logs here, boxes and host work in `boxes.py`.

The shared fleet (its runner rows, capacity rollup and the three control verbs) was deleted
with the fleet itself; `tests/test_boundary.py` holds the namespace to GET-only again. The auth
boundary is fail-closed: staff session only, never a bearer token.

The response DTOs live in `schemas.py` and are imported straight back below.
"""

from django.http import StreamingHttpResponse
from ninja import Router
from ninja.errors import HttpError

from devtools import logstore
from devtools.models import Run, RunJob

from .auth import StaffSessionAuth
from .schemas import RunJobDetailOut, RunJobSummaryOut, RunOut

router = Router(auth=StaffSessionAuth())

# ── Helpers ─────────────────────────────────────────────────────────────────


def _iso(dt) -> str | None:
    return dt.isoformat() if dt else None


def _has_log(job) -> bool:
    return bool(job.log_uri or job.log_text)


# ── Endpoints ───────────────────────────────────────────────────────────────


@router.get('/runs', response=list[RunOut])
def list_runs(request, limit: int = 100):
    from django.db.models import Count

    runs = (Run.objects.select_related('project', 'owner').annotate(job_count=Count('jobs')))[
        :limit
    ]
    return [
        RunOut(
            id=r.id,
            project_id=r.project_id,
            project_name=r.project.name,
            client=r.owner.username,
            status=r.status,
            intelligence_level=r.intelligence_level,
            started_at=_iso(r.started_at),
            completed_at=_iso(r.completed_at),
            created_at=_iso(r.created_at),
            job_count=r.job_count,
        )
        for r in runs
    ]


@router.get('/runs/{run_id}/jobs', response=list[RunJobSummaryOut])
def run_jobs(request, run_id: int):
    jobs = RunJob.objects.filter(run_id=run_id).order_by('created_at')
    return [
        RunJobSummaryOut(
            id=j.id,
            status=j.status,
            ticket_id=j.ticket_id,
            claimed_at=_iso(j.claimed_at),
            completed_at=_iso(j.completed_at),
            heartbeat_at=_iso(j.heartbeat_at),
            lease_expires_at=_iso(j.lease_expires_at),
            created_at=_iso(j.created_at),
        )
        for j in jobs
    ]


@router.get('/jobs/{job_id}', response=RunJobDetailOut)
def job_detail(request, job_id: int):
    try:
        j = RunJob.objects.select_related('project').get(id=job_id)
    except RunJob.DoesNotExist:
        raise HttpError(404, 'Job not found')
    return RunJobDetailOut(
        id=j.id,
        run_id=j.run_id,
        project_id=j.project_id,
        project_name=j.project.name,
        status=j.status,
        ticket_id=j.ticket_id,
        claimed_at=_iso(j.claimed_at),
        completed_at=_iso(j.completed_at),
        heartbeat_at=_iso(j.heartbeat_at),
        lease_expires_at=_iso(j.lease_expires_at),
        created_at=_iso(j.created_at),
        has_log=_has_log(j),
        log_uri=j.log_uri,
        log_size_bytes=j.log_size_bytes,
        log_stored_at=_iso(j.log_stored_at),
    )


@router.get('/jobs/{job_id}/log')
def job_log(request, job_id: int):
    """Stream the externalized log as text/plain. Falls back to log_text for old
    rows or when the store write failed. 404 if neither exists."""
    try:
        j = RunJob.objects.get(id=job_id)
    except RunJob.DoesNotExist:
        raise HttpError(404, 'Job not found')

    filename = f'job-{j.id}.log'
    if j.log_uri:
        try:
            text = logstore.read(j.log_uri)
        except FileNotFoundError:
            raise HttpError(404, 'Log not found')
    elif j.log_text:
        text = j.log_text.encode('utf-8')
    else:
        raise HttpError(404, 'No log for this job')

    resp = StreamingHttpResponse(iter([text]), content_type='text/plain; charset=utf-8')
    resp['Content-Disposition'] = f'inline; filename="{filename}"'
    return resp


from . import boxes  # noqa: E402, F401  -- registers /boxes and /host-work on `router`
