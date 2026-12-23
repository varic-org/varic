"""A project's repository verdict: can its workspace's code host connection push there.

The account verdict lives on the workspace's `Connection` (`code_hosts.workspace`); this one
lives on the `Project`. The credential gate reads both (`core_credentials._credential_status_out`).
"""

from django.utils import timezone

from ..code_hosts import HOSTS
from ..code_hosts.workspace import acting_token, repo_answer

_FIELDS = ['repo_checked_at', 'repo_check_error', 'repo_reachable']


def repo_verdict(project, full_name=None, host=None):
    """The host's answer on push access with the token the project's runs spend, or None when
    there is no token or repository."""
    host = host or project.repository[0]
    full_name = project.github_repo if full_name is None else full_name
    return verdict_for(project.workspace, host, full_name, project)


def verdict_for(workspace, host, full_name, project=None):
    if not full_name or host not in HOSTS or (workspace is None and project is None):
        return None
    token = acting_token(workspace, host, project)
    return HOSTS[host].repo_access(token, full_name) if token else None


def record_repo(project, verdict, save=True) -> None:
    """Stamp `verdict` on the project. None or unreached: not checked yet, and not blocking."""
    if verdict is None or verdict.unreached:
        project.repo_checked_at, project.repo_check_error, project.repo_reachable = None, '', True
    else:
        project.repo_checked_at = timezone.now()
        project.repo_reachable = bool(verdict.ok)
        answer = repo_answer(project.github_repo, verdict, project.repository[0])
        project.repo_check_error = answer['error'][:300]
    if save:
        project.save(update_fields=_FIELDS)


def revalidate_repo(project) -> None:
    record_repo(project, repo_verdict(project))


def repo_out(project) -> dict:
    host, full_name = project.repository
    unconnected = bool(full_name) and host in HOSTS and not acting_token(None, host, project)
    state = (
        ''
        if not full_name
        else 'unconnected'
        if unconnected
        else 'refused'
        if not project.repo_reachable
        else 'ok'
        if project.repo_checked_at
        else 'unchecked'
    )
    return {
        'host': host,
        'full_name': full_name,
        'state': state,
        'error': HOSTS[host].NOT_CONNECTED if unconnected else project.repo_check_error or '',
        'checked_at': project.repo_checked_at.isoformat() if project.repo_checked_at else None,
        'web_url': HOSTS[host].web_url(full_name) if full_name and host in HOSTS else '',
    }
