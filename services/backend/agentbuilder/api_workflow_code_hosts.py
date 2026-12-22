"""Code hosts, connected once per workspace in Integrations (`devtools.code_hosts`).

Every surface reads `GET /code-hosts/`. Connect, token save and disconnect are admin-only;
any member reads, checks and asks about a repository.
"""

import logging

from ninja import Schema
from ninja.errors import HttpError

from devtools.code_hosts import workspace as hosts
from devtools.models import GitHubAccount

from .api_workflow_ns import aw

router = aw.router
logger = logging.getLogger('varic.agentbuilder')


class CodeHostRepo(Schema):
    full_name: str
    private: bool = False
    push: bool = False
    used_by: list[str] = []
    #: '' | 'gone' (a project's repository Varic can no longer reach) | 'install' (the GitHub
    #: App is not installed on the account that owns it).
    problem: str = ''


class CodeHostOut(Schema):
    host: str
    label: str
    connected: bool
    #: 'app' (Connect GitHub) | 'token'.
    via: str = ''
    login: str = ''
    connected_by: str = ''
    #: The account verdict: valid | invalid | expired | unchecked ('' when not connected).
    state: str = ''
    error: str = ''
    checked_at: str | None = None
    repos: list[CodeHostRepo] = []
    repos_error: str = ''
    can_manage: bool = False
    app_available: bool = False
    #: False when the connection is turned off: runs get no token from it.
    enabled: bool = True
    connection_id: int | None = None


class CodeHostTokenIn(Schema):
    workspace_id: int | None = None
    token: str


class CodeHostWorkspaceIn(Schema):
    workspace_id: int | None = None


class CodeHostUseGrantIn(Schema):
    workspace_id: int | None = None
    connect_id: str


class CodeHostRepoCheckIn(Schema):
    workspace_id: int | None = None
    full_name: str


class CodeHostRepoCheckOut(Schema):
    full_name: str
    #: 'ok' | 'refused' | 'unchecked' (the host could not be reached).
    state: str
    error: str = ''


class CodeHostDisconnectOut(Schema):
    projects: int


class GrantNotReadyOut(Schema):
    #: unset (the round trip has not landed) | pending (an org admin must approve) |
    #: incomplete (no repositories chosen yet) | revoked.
    status: str
    detail: str


_NOT_READY = {
    'unset': 'Waiting for GitHub. Finish in the window that opened.',
    'pending': 'Waiting for an organization admin to approve Varic on GitHub.',
    'incomplete': 'Choose the repositories Varic may use on GitHub.',
    'revoked': 'GitHub took back this connection. Connect GitHub again.',
}


def _workspace(request, workspace_id):
    from devtools.api.projects import _active_workspace_or_403

    return _active_workspace_or_403(request, workspace_id)


def _call(fn, *args):
    try:
        return fn(*args)
    except (ValueError, LookupError) as exc:
        raise HttpError(400, str(exc)) from None


@router.get('/code-hosts/', response=list[CodeHostOut])
def list_code_hosts(request, workspace_id: int | None = None, repos: int = 1):
    """`repos=0` skips the repository list, for a surface that needs only who is connected."""
    return hosts.status(request.user, _workspace(request, workspace_id), repos=bool(repos))


@router.post('/code-hosts/{host}/token/', response=CodeHostOut)
def save_code_host_token(request, host: str, data: CodeHostTokenIn):
    """Checked against the account first: a token the host refuses is not saved."""
    hosts.host_or_404(host)
    workspace = _workspace(request, data.workspace_id)
    hosts.manage(request, workspace)
    return _call(hosts.save_token, request.user, workspace, host, data.token)


@router.post('/code-hosts/{host}/check/', response=CodeHostOut)
def check_code_host(request, host: str, data: CodeHostWorkspaceIn):
    hosts.host_or_404(host)
    return _call(hosts.check, request.user, _workspace(request, data.workspace_id), host)


@router.delete('/code-hosts/{host}/', response=CodeHostDisconnectOut)
def disconnect_code_host(request, host: str, workspace_id: int | None = None):
    """Removes the connection from Varic only; access on the host is revoked there."""
    hosts.host_or_404(host)
    workspace = _workspace(request, workspace_id)
    hosts.manage(request, workspace)
    return {'projects': hosts.disconnect(workspace, host)}


@router.post('/code-hosts/{host}/repos/check/', response=CodeHostRepoCheckOut)
def check_code_host_repo(request, host: str, data: CodeHostRepoCheckIn):
    """Push access to one repository, before a project exists to hold the answer."""
    hosts.host_or_404(host)
    workspace = _workspace(request, data.workspace_id)
    return _call(hosts.check_repo, workspace, host, data.full_name.strip())


@router.post('/code-hosts/github/use-grant/', response={200: CodeHostOut, 409: GrantNotReadyOut})
def use_github_grant(request, data: CodeHostUseGrantIn):
    """Make the grant the caller's Connect GitHub round trip produced the workspace's GitHub.
    409 names what the round trip still waits on; the caller polls until it lands."""
    workspace = _workspace(request, data.workspace_id)
    hosts.manage(request, workspace)
    account = (
        GitHubAccount.objects.filter(user=request.user, connect_id=data.connect_id).first()
        if data.connect_id
        else None
    )
    status = _granted(account)
    if status != GitHubAccount.Status.CONNECTED:
        return 409, {'status': status, 'detail': _NOT_READY[status]}
    return hosts.use_grant(request.user, workspace, 'github', account.token, account.account_login)


def _granted(account) -> str:
    """The grant's status after asking GitHub which installations it reaches: connected,
    pending (an org admin must approve), incomplete (no installation), revoked or unset."""
    from .github_app import GitHubTokenRevoked, granted_repositories

    if account is None:
        return 'unset'
    waiting = 'pending' if account.status == GitHubAccount.Status.PENDING else 'incomplete'
    if account.status == GitHubAccount.Status.REVOKED:
        return account.status
    if not account.token:
        return waiting
    try:
        ids, _ = granted_repositories(account.token)
    except GitHubTokenRevoked:
        account.status = GitHubAccount.Status.REVOKED
        account.save(update_fields=['status', 'updated_at'])
        return account.status
    except Exception as exc:
        logger.warning('[code-hosts] grant listing failed: %s', type(exc).__name__)
        raise HttpError(502, 'Could not reach GitHub. Try again in a moment.') from None
    first = ids[0] if ids else None
    status = GitHubAccount.Status.CONNECTED if first else account.status
    if (account.installation_id, account.status) != (first, status):
        account.installation_id, account.status = first, status
        account.save(update_fields=['installation_id', 'status', 'updated_at'])
    return status if first else waiting
