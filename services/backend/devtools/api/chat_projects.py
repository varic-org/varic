"""`GET` the projects a chat may read besides its own — the Sources picker's Projects rows.

ONE RULE, `rule.listed`: what this lists is exactly what a send may tick, so a row the picker
shows is never refused on the send and a project the send would refuse is never shown. On the
desktop that includes the team's cloud projects, read through its Varic server.
"""

from .. import api
from .. import chat_projects as rule
from ..schemas import ChatProjectRow, ChatProjectsOut
from .members import _workspace_member_or_403

router = api.router


def _out(user, workspace, exclude=None) -> ChatProjectsOut:
    rows, unreached = rule.listed(user, workspace, exclude)
    return ChatProjectsOut(
        projects=[
            ChatProjectRow(
                id=rule.row_id(p),
                name=p.name,
                repo=p.github_repo or '',
                mode='local' if p.execution_mode == 'local' else 'cloud',
                online=rule.online(p),
            )
            for p in rows
        ],
        unreached=unreached,
    )


@router.get('/chat/projects/', response=ChatProjectsOut)
def project_chat_projects(request, project_id: int):
    """The open project's chat: the workspace's other readable projects."""
    project = api.get_project_or_404(request, project_id)
    return _out(request.user, project.workspace, exclude=project)


@router.get('/workspaces/{workspace_id}/chat/projects/', response=ChatProjectsOut)
def workspace_chat_projects(request, workspace_id: int):
    """The workspace AI Chat: every readable project of the workspace."""
    workspace = _workspace_member_or_403(request, workspace_id).workspace
    return _out(request.user, workspace)
