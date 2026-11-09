"""Move a project to another box in its workspace (`devtools/box_move.py` does the moving).

Anyone who can open the project can see where it lives and how a move is going; only its
owner can start one. Another workspace's box is a 404, never a 403: a probe must not learn it
exists.

`router` IS api.py's router, so these routes register on import.
"""

from ninja.errors import HttpError

from .. import api, box_move
from ..models import WorkerHost
from ..schemas import BoxChoice, MoveBoxOut
from .host import _box_or_404, _box_row

router = api.router


def _out(request, project) -> MoveBoxOut:
    default_id = project.workspace.default_box_id if project.workspace_id else None
    hosts = list(WorkerHost.objects.filter(workspace_id=project.workspace_id).order_by('id'))
    current = next((h for h in hosts if h.id == project.box_id), None)
    return MoveBoxOut(
        box=_box_row(current, default_id) if current else None,
        boxes=[_box_row(h, default_id) for h in hosts if not h.this_computer],
        can_move=api.manages(project, request.user),
        **box_move.status(project),
    )


@router.get('/projects/{project_id}/move-box/', response=MoveBoxOut)
def move_box_status(request, project_id: int):
    return _out(request, api.get_project_or_404(request, project_id))


@router.post('/projects/{project_id}/move-box/', response=MoveBoxOut)
def move_box(request, project_id: int, payload: BoxChoice):
    project = api.get_owned_project_or_404(request, project_id)
    target = _box_or_404(project.workspace_id, payload.box_id)
    try:
        box_move.start(project, target)
    except box_move.MoveRefused as refusal:
        raise HttpError(409, str(refusal)) from None
    return _out(request, project)


@router.delete('/projects/{project_id}/move-box/', response=MoveBoxOut)
def cancel_move_box(request, project_id: int):
    """Take back a move that has not landed (`box_move.cancel` says which ones can be)."""
    project = api.get_owned_project_or_404(request, project_id)
    try:
        box_move.cancel(project)
    except box_move.MoveRefused as refusal:
        raise HttpError(409, str(refusal)) from None
    return _out(request, project)
