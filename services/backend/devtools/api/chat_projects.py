"""`GET` the projects a chat may read besides its own — the Sources picker's Projects rows.

ONE RULE, `rule.readable`: what this lists is exactly what a send may tick, so a
row the picker shows is never refused on the send and a project the send would refuse is
never shown.
"""

from .. import api
from .. import chat_projects as rule
from ..schemas import ChatProjectRow
from .members import _workspace_member_or_403

router = api.router


def _rows(user, workspace, exclude=None):
    return [
        ChatProjectRow(id=f'{rule.PREFIX}{p.id}', name=p.name, repo=p.github_repo or '')
        for p in rule.readable(user, workspace, exclude)
    ]


@router.get('/chat/projects/', response=list[ChatProjectRow])
def project_chat_projects(request, project_id: int):
    """The open project's chat: the workspace's other readable projects."""
    project = api.get_project_or_404(request, project_id)
    return _rows(request.user, project.workspace, exclude=project)


@router.get('/workspaces/{workspace_id}/chat/projects/', response=list[ChatProjectRow])
def workspace_chat_projects(request, workspace_id: int):
    """The workspace AI Chat: every readable project of the workspace."""
    workspace = _workspace_member_or_403(request, workspace_id).workspace
    return _rows(request.user, workspace)
