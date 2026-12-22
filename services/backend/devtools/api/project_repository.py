"""A project's repository: picked from its workspace's code host connection, push checked.

`router` IS api.py's router, so these routes register on import (`api/__init__.py`'s tail).
"""

from ninja import Schema
from ninja.errors import HttpError

from .. import api, box_move
from ..code_hosts import HOSTS
from ..code_hosts import workspace as hosts
from .core_credentials_github import record_repo, repo_out, repo_verdict

router = api.router


class RepositoryIn(Schema):
    host: str
    full_name: str


class RepositoryOut(Schema):
    host: str
    full_name: str
    #: '' (none) | 'ok' | 'refused' | 'unchecked' (not checked yet) | 'unconnected'.
    state: str
    error: str = ''
    checked_at: str | None = None
    web_url: str = ''


def picked(workspace, host, full_name, project=None):
    """(the host's own name, push verdict) for a repository the connection reaches, asked
    once. 409 when not connected, refused or unpushable; 404 when it cannot see it. An
    unreachable host gives the name as typed, not checked yet."""
    try:
        name, verdict = hosts.lookup(workspace, host, full_name, project)
    except ValueError as exc:
        raise HttpError(409, str(exc)) from None
    except LookupError as exc:
        raise HttpError(404, str(exc)) from None
    if not verdict.ok and not verdict.unreached:
        raise HttpError(409, hosts.repo_answer(name, verdict, host)['error'])
    return name, verdict


@router.put('/projects/{project_id}/repository/', response=RepositoryOut)
def put_repository(request, project_id: int, data: RepositoryIn):
    """Pick the project's repository. Push access is checked first: refused is not saved,
    unreached is saved as not checked yet."""
    project = api.get_owned_project_or_404(request, project_id)
    host = data.host
    hosts.host_or_404(host)
    full_name, verdict = picked(project.workspace, host, data.full_name.strip(), project)
    changed = (project.repo_host, project.github_repo) != (host, full_name)
    project.repo_host, project.github_repo = host, full_name
    if changed:
        project.branch_from, project.branch_confirmed_at = '', None
    record_repo(project, verdict, save=False)
    project.save(update_fields=[
        'repo_host', 'github_repo', 'branch_from', 'branch_confirmed_at',
        'repo_checked_at', 'repo_check_error', 'repo_reachable', 'updated_at',
    ])  # fmt: skip
    if changed:
        from .projects import _learn_branch

        _learn_branch(project, '')
        box_move.retry_copy(project)
    api._maybe_enqueue_rulebook_scan(project)
    return repo_out(project)


@router.get('/projects/{project_id}/repository/', response=RepositoryOut)
def get_repository(request, project_id: int):
    return repo_out(api.get_project_or_404(request, project_id))


@router.post('/projects/{project_id}/repository/check/', response=RepositoryOut)
def check_repository(request, project_id: int):
    project = api.get_project_or_404(request, project_id)
    if not project.github_repo:
        raise HttpError(400, 'This project has no repository yet.')
    host = project.repository[0]
    try:
        hosts.connected_token(project.workspace, HOSTS[host])
    except ValueError as exc:
        raise HttpError(409, str(exc)) from None
    record_repo(project, repo_verdict(project))
    api._maybe_enqueue_rulebook_scan(project)
    return repo_out(project)
