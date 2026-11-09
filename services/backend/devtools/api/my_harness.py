"""`/workspaces/{id}/my-harness/`: on the desktop app, MY harness for the hosted workspace the
page shows -- just me, kept on this computer, never sent to the Varic server. Work here with no
harness of its own runs on it while it can run, ahead of the team's default
(`harness.resolve.workspace_default`). The answer says which of the two is in use.

`router` IS api.py's router, so these routes register on import (`api/__init__.py`'s tail).
"""

from ninja import Body
from ninja.errors import HttpError

from .. import api, this_computer
from ..harness import resolve as harness_resolve
from ..models import DevToolsHarness, WorkspaceCredential
from ..team_pass import harness_row
from .members import _workspace_member_or_403

router = api.router

DESKTOP_ONLY = 'Your own harness lives in the Varic desktop app.'


def _workspace(request, workspace_id: int):
    if not this_computer._desktop():
        raise HttpError(404, DESKTOP_ONLY)
    return _workspace_member_or_403(request, workspace_id).workspace


def _answer(workspace) -> dict:
    from ..credresolve.team import team_harness

    mine = harness_resolve.mine(workspace)
    team = team_harness()
    ran = {
        k: bool(row) and harness_resolve.runnable(row, None, workspace)
        for k, row in (('mine', mine), ('team', team))
    }
    side = lambda k, row: (
        {'id': row.get('id', ''), 'name': row.get('name', ''), 'runnable': ran[k]} if row else None
    )  # noqa: E731
    # The one that runs here is THE resolution's answer (`workspace_default`), never a rule of
    # this route's own.
    runs = (harness_resolve.workspace_default(None, workspace) or {}).get('id')
    in_use = (
        'mine' if mine and runs == mine.get('id') and (ran['mine'] or not team) else
        'team' if team and runs == team.get('id') else
        'mine' if mine and runs == mine.get('id') else None
    )  # fmt: skip
    return {'mine': side('mine', mine), 'team': side('team', team), 'in_use': in_use}


@router.get('/workspaces/{workspace_id}/my-harness/')
def get_my_harness(request, workspace_id: int):
    return _answer(_workspace(request, workspace_id))


@router.put('/workspaces/{workspace_id}/my-harness/')
def set_my_harness(request, workspace_id: int, data: dict = Body(...)):
    """{harness_id}: a built-in or one of this person's own."""
    workspace = _workspace(request, workspace_id)
    from django.db.models import Q

    harness = DevToolsHarness.objects.filter(
        Q(is_builtin=True) | Q(owner=request.user), pk=str(data.get('harness_id') or '')
    ).first()
    if harness is None:
        raise HttpError(404, 'Harness not found')
    row = WorkspaceCredential.of(workspace, create=True)
    row.harness = harness
    row.save(update_fields=['harness'])
    return {**_answer(workspace), 'harness_name': harness_row(harness)['name']}


@router.delete('/workspaces/{workspace_id}/my-harness/')
def clear_my_harness(request, workspace_id: int):
    """Back to the team's default here."""
    workspace = _workspace(request, workspace_id)
    row = WorkspaceCredential.of(workspace)
    if row is not None and row.harness_id:
        row.harness = None
        row.save(update_fields=['harness'])
    return _answer(workspace)
