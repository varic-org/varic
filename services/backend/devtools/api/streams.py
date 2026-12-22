"""Workstreams (UI): list, create, rename, archive, discard.

`router` IS api.py's router, so these routes register on import. Shared names are read
as `api.<name>`.
"""

from django.db import transaction
from django.utils import timezone
from ninja.errors import HttpError

from integrations.tracker import TrackerError

from .. import api, branch_claim, branch_naming, issue_keys, trackers, workstream_chat
from ..models import RunSession
from ..schemas import StreamCreate, StreamOut, StreamUpdate

router = api.router


@router.get('/streams/', response=list[StreamOut])
def list_streams(request, project_id: int):
    project = api.get_project_or_404(request, project_id)
    # Only workstreams built by chatting: a ticket run's session is not one.
    streams = RunSession.objects.filter(
        project=project,
        auto_close=False,
        status=RunSession.Status.ACTIVE,
        build_session__isnull=False,
    ).order_by('-created_at')
    return [api._stream_to_out(s) for s in streams]


@router.post('/streams/', response=StreamOut)
def create_stream(request, payload: StreamCreate, project_id: int):
    project = api.get_project_or_404(request, project_id)
    name = (payload.name or '').strip()
    if not name:
        raise HttpError(400, 'Workstream name is required')
    if why := workstream_chat.refusal(project):
        raise HttpError(409, why)
    target_branch = api._normalize_target_branch(project, payload.target_branch)
    work_branch = api._normalize_work_branch(project, payload.work_branch, target_branch)
    key = issue_keys.clean_key(payload.issue_key) if (payload.issue_key or '').strip() else ''
    if not key and not payload.create_issue and issue_keys.naming(project).require_issue_key:
        raise HttpError(400, 'This workspace requires a ticket. Link one or create one.')
    # The tracker first, before any row: no network call sits between creating the workstream
    # and storing its branch, and a create that fails leaves nothing behind.
    try:
        found = trackers.resolve(project, key, payload.create_issue, name)
    except TrackerError as exc:
        raise HttpError(502, str(exc)) from None
    with transaction.atomic():
        stream = RunSession.objects.create(
            owner=project.owner,
            project=project,
            name=name,
            auto_close=False,
            status=RunSession.Status.ACTIVE,
            target_branch=target_branch,
            user_owned_branch=bool(work_branch),
        )
        notice = trackers.apply(stream, key, found, request.user)
        key = issue_keys.key_of(stream)
        # The user's own branch when they picked one, else one Varic names from the
        # workspace's template. The issue key is known only now, so it must be given at
        # creation to reach the branch.
        branch_claim.store(
            stream,
            lambda: (
                work_branch
                or branch_naming.mint_branch(
                    name,
                    f's{stream.id}',
                    f'runner/stream-{stream.id}',
                    template=issue_keys.naming(project).branch_template,
                    target=target_branch or project.default_branch,
                    taken=lambda b: api._branch_taken(project, b),
                    issue=key,
                )
            ),
        )
    workstream_chat.start(stream, request.user)
    out = api._stream_to_out(stream)
    out.notice = notice
    return out


@router.patch('/streams/{stream_id}/', response=StreamOut)
def update_stream(request, stream_id: int, payload: StreamUpdate, project_id: int):
    project = api.get_project_or_404(request, project_id)
    stream = api.get_stream_or_404(request, project, stream_id)
    name = (payload.name or '').strip()
    if not name and (payload.name is not None or payload.approvals is None):
        raise HttpError(400, 'Workstream name is required')
    if payload.approvals is not None:
        if stream.build_session is None:
            raise HttpError(400, 'Only a workstream built by chatting has this setting.')
        try:
            workstream_chat.ask_as(stream, payload.approvals)
        except ValueError as e:
            raise HttpError(400, str(e)) from e
    if name:
        stream.name = name
        stream.save(update_fields=['name'])
    return api._stream_to_out(stream)


@router.post('/streams/{stream_id}/archive/', response=StreamOut)
def archive_stream(request, stream_id: int, project_id: int):
    project = api.get_project_or_404(request, project_id)
    stream = api.get_stream_or_404(request, project, stream_id)
    stream.status = RunSession.Status.CLOSED
    stream.closed_at = timezone.now()
    stream.save(update_fields=['status', 'closed_at'])
    return api._stream_to_out(stream)


@router.delete('/streams/{stream_id}/', response={204: None})
def discard_stream(request, stream_id: int, project_id: int):
    """Permanently delete a workstream (archive only closes it)."""
    project = api.get_project_or_404(request, project_id)
    stream = api.get_stream_or_404(request, project, stream_id)
    # The row goes; the git ref stays on the remote, often with an open pull request, so
    # its name stays refused (`RetiredBranch`).
    api._retire_branch(stream)
    stream.delete()
    return 204, None
