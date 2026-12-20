"""Acting on GitHub as Varic (`Workspace.github_identity`): whether a project does, and the
short-lived token of Varic's GitHub App that lets it, for one repository.

A repository's name is free text and the App is installed for many customers, so the App's
word proves nothing about who is asking: the project's OWN GitHub token must show it can push
to that exact repository first. Every failure is an `Unavailable` with a reason a person can
read, and the caller then acts from the connected account, carrying that reason.
"""

import logging
import re

import requests

from agentbuilder import github_app, github_app_token
from agentbuilder.integrations.github import GITHUB_API

from . import local_box
from .credresolve import github_token_for
from .models import Workspace
from .slugs import repo_path

logger = logging.getLogger('varic.devtools')

_TIMEOUT = 8
_REPO = re.compile(r'(?!\.{1,2}/)[\w.-]+/(?!\.{1,2}$)[\w.-]+', re.ASCII)

NOT_CONFIGURED = 'not_configured'
NOT_CONNECTED = 'not_connected'
NO_PUSH = 'no_push'
NOT_INSTALLED = 'not_installed'
NO_PERMISSION = 'no_permission'
UNKNOWN = 'unknown'

SAID = {
    NOT_CONFIGURED: 'This server isn’t set up to act on GitHub as Varic.',
    NOT_CONNECTED: 'GitHub isn’t connected for this project.',
    NO_PUSH: 'The connected account can’t push to this repository.',
    NOT_INSTALLED: 'Varic isn’t installed on this repository.',
    NO_PERMISSION: 'Varic isn’t allowed to write to this repository’s pull requests.',
    UNKNOWN: 'Varic couldn’t check this repository with GitHub.',
}


class Unavailable(Exception):
    """Varic cannot act on this repository. `state` is why; `said` says it."""

    def __init__(self, state: str):
        super().__init__(state)
        self.state = state
        self.said = SAID[state]


def acts(project) -> bool:
    """Whether this project's pull requests, comments and reviews are meant to be Varic's. Never
    on a person's own computer, which holds no App key."""
    workspace = project.workspace
    chosen = workspace.github_identity if workspace else Workspace.GitHubIdentity.VARIC
    return chosen == Workspace.GitHubIdentity.VARIC and not local_box.on_this_computer()


def _can_push(token: str, full_name: str) -> bool:
    """Whether THIS token may push to the repository, asked of the address `git push` asks
    first; nothing is sent. The API's `permissions.push` is the account's role, and reads true
    for a token its owner limited to other repositories."""
    with requests.get(
        f'https://github.com/{full_name}.git/info/refs',
        params={'service': 'git-receive-pack'},
        auth=('x-access-token', token),
        timeout=_TIMEOUT,
        allow_redirects=False,
        stream=True,
    ) as resp:
        if resp.status_code in (401, 403, 404):
            return False
        if resp.status_code != 200:
            raise Unavailable(UNKNOWN)
        return True


def _provable_repo(project, repo: str) -> tuple[int, str]:
    """`(id, full name)` of `repo` ('' = the project's) as GitHub knows it, once the project's
    own token has shown push access to it."""
    token = github_token_for(project)
    repo = repo_path(repo or project.github_repo)
    if not token or not repo:
        raise Unavailable(NOT_CONNECTED)
    if not _REPO.fullmatch(repo):
        raise Unavailable(NO_PUSH)
    resp = requests.get(
        f'{GITHUB_API}/repos/{repo}', headers=github_app._auth_headers(token), timeout=_TIMEOUT
    )
    if resp.status_code in (401, 404):
        raise Unavailable(NO_PUSH)
    if resp.status_code != 200:
        raise Unavailable(UNKNOWN)
    body = resp.json()
    if (body.get('permissions') or {}).get('push') is not True:
        raise Unavailable(NO_PUSH)
    repo_id, full_name = body.get('id'), body.get('full_name') or ''
    if type(repo_id) is not int or not _REPO.fullmatch(full_name):
        raise Unavailable(UNKNOWN)
    if not _can_push(token, full_name):
        raise Unavailable(NO_PUSH)
    return repo_id, full_name


def _installation(project, repo: str = '') -> tuple[int, int]:
    """`(installation id, repository id)`, or `Unavailable`. Fails closed on anything."""
    try:
        github_app_token.app_jwt()  # no key: say so before asking GitHub anything
        repo_id, full_name = _provable_repo(project, repo)
        return github_app_token.installation_for(full_name), repo_id
    except Unavailable:
        raise
    except github_app_token.AppNotConfigured:
        raise Unavailable(NOT_CONFIGURED) from None
    except github_app_token.NotInstalled:
        raise Unavailable(NOT_INSTALLED) from None
    except github_app_token.NotPermitted:
        raise Unavailable(NO_PERMISSION) from None
    except Exception as exc:
        logger.warning(
            '[varic-github] project %s: check failed: %s', project.id, type(exc).__name__
        )
        raise Unavailable(UNKNOWN) from None


def problem(project) -> Unavailable | None:
    """Why Varic cannot act on this project's repository now, or None when it can."""
    try:
        _installation(project)
    except Unavailable as exc:
        return exc
    return None


def install_page(project, state: str) -> str:
    """The GitHub page that puts Varic on this project's repository. GitHub's generic install
    page asks which account, and an answer other than the repository's own changes nothing here;
    an account that has the App already needs the repository added to it, not an install."""
    try:
        github_app_token.app_jwt()
        repo_id, full_name = _provable_repo(project, '')
        owner = full_name.split('/')[0]
        page = github_app_token.settings_page_for(owner)
        if page:
            return page
        resp = requests.get(
            f'{GITHUB_API}/users/{owner}',
            headers=github_app._auth_headers(github_token_for(project)),
            timeout=_TIMEOUT,
        )
        owner_id = resp.json().get('id') if resp.status_code == 200 else None
        if type(owner_id) is not int:
            raise Unavailable(UNKNOWN)
        return github_app.install_on_url(state, owner_id, repo_id)
    except Unavailable:
        raise
    except github_app_token.AppNotConfigured:
        raise Unavailable(NOT_CONFIGURED) from None
    except Exception as exc:
        logger.warning('[varic-github] project %s: install: %s', project.id, type(exc).__name__)
        raise Unavailable(UNKNOWN) from None


def token_for(project, repo: str = '') -> str:
    """A short-lived token that can open and comment on pull requests on `repo` ('' = the
    project's) and do nothing on any other, or `Unavailable`."""
    installation_id, repo_id = _installation(project, repo)
    try:
        return github_app_token.mint(installation_id, repo_id)
    except Exception as exc:
        logger.warning('[varic-github] project %s: mint failed: %s', project.id, type(exc).__name__)
        raise Unavailable(UNKNOWN) from None


def connected_login(project) -> str:
    """The connected account's login, '' when there is none or GitHub did not say."""
    token = github_token_for(project)
    if not token:
        return ''
    try:
        return str(github_app.authenticated_user(token).get('login') or '')
    except Exception:
        return ''
