"""Who Varic acts as on GitHub: the workspace's choice, and whether each project's repository
lets it.

`router` IS api.py's router, so the routes register on import.
"""

from django.core import signing
from ninja.errors import HttpError

from .. import api, varic_github
from ..models import Workspace
from ..schemas import (
    GitHubIdentityOut,
    InstallPageOut,
    VaricOnGitHubOut,
)
from ..slugs import repo_path
from .naming import _member_or_404

router = api.router


@router.get('/workspaces/{workspace_id}/github-identity/', response=GitHubIdentityOut)
def get_github_identity(request, workspace_id: int):
    return GitHubIdentityOut(
        identity=_member_or_404(request, workspace_id).workspace.github_identity
    )


@router.put('/workspaces/{workspace_id}/github-identity/', response=GitHubIdentityOut)
def set_github_identity(request, workspace_id: int, payload: GitHubIdentityOut):
    """Admins only: it names who every project's pull requests and comments come from."""
    _member_or_404(request, workspace_id)
    ws = api._workspace_admin_or_403(request, workspace_id)
    if payload.identity not in Workspace.GitHubIdentity.values:
        raise HttpError(400, f'Invalid identity: {payload.identity}')
    ws.github_identity = payload.identity
    ws.save(update_fields=['github_identity', 'updated_at'])
    return GitHubIdentityOut(identity=ws.github_identity)


@router.get('/projects/{project_id}/varic-on-github/', response=VaricOnGitHubOut)
def varic_on_github(request, project_id: int):
    """Whether Varic can act on this project's repository now, asked of GitHub, and the account
    that acts otherwise."""
    project = api.get_project_or_404(request, project_id)
    problem = varic_github.problem(project)
    return VaricOnGitHubOut(
        state=problem.state if problem else 'ready',
        reason=problem.said if problem else '',
        repo=repo_path(project.github_repo),
        account_login=varic_github.connected_login(project),
    )


@router.get('/projects/{project_id}/varic-on-github/install/', response=InstallPageOut)
def varic_install_page(request, project_id: int):
    """Where on GitHub to put Varic on this project's repository."""
    project = api.get_project_or_404(request, project_id)
    # Here, not at the top: that module loads the agentbuilder routes, which load this one.
    from agentbuilder.api_workflow_github_oauth import _SALT

    state = signing.dumps({'install_only': True}, salt=_SALT)
    try:
        return InstallPageOut(url=varic_github.install_page(project, state))
    except varic_github.Unavailable as exc:
        raise HttpError(409, exc.said) from None
