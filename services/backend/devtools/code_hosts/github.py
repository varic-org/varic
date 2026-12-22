"""GitHub as a code host: who a token is, what it reaches, and whether it can push."""

from __future__ import annotations

import httpx
from django.conf import settings

from credentials_core import GITHUB, GITHUB_PAT, Verdict, row_for
from credentials_core.validate import _github_repo_access

from .errors import HostRefused, HostUnreached

INTEGRATION = GITHUB
KIND = GITHUB_PAT
LABEL = 'GitHub'
API = 'https://api.github.com'
TIMEOUT_S = 10
PER_PAGE = 100
MAX_PAGES = 10
#: A classic token must carry this scope to push a branch and open a pull request.
REQUIRED_SCOPE = 'repo'

NOT_CONNECTED = 'GitHub isn’t connected yet. Connect it in Integrations.'
TURNED_OFF = 'GitHub is turned off. Runs get no GitHub until it’s turned on.'
UNREACHED = 'Could not reach GitHub. Try again in a moment.'
NOT_REACHED = 'That repository is not one Varic can reach on GitHub.'
REFUSED = 'GitHub didn’t accept this token. Check it was copied whole and hasn’t expired.'
NO_REPO_SCOPE = (
    'This token is missing the repo scope. Give it the repo scope, or use a fine-grained token.'
)


def _headers(token):
    return {'Authorization': f'Bearer {token}', 'Accept': 'application/vnd.github+json',
            'X-GitHub-Api-Version': '2022-11-28'}  # fmt: skip


def _get(token, path, params=None, timeout=TIMEOUT_S):
    try:
        return httpx.get(f'{API}{path}', headers=_headers(token), params=params, timeout=timeout)
    except httpx.HTTPError as exc:
        raise HostUnreached(type(exc).__name__) from None


def app_available() -> bool:
    """Whether Connect GitHub can run here: the GitHub App is configured."""
    return bool(
        settings.GITHUB_CLIENT_ID and settings.GITHUB_CLIENT_SECRET and settings.GITHUB_APP_SLUG
        and settings.GITHUB_OAUTH_REDIRECT_URI and settings.GITHUB_OAUTH_SUCCESS_URL
    )  # fmt: skip


def via_of(token: str) -> str:
    """'app' for a GitHub App user token, else 'token'."""
    return 'app' if (token or '').startswith('ghu_') else 'token'


def account(token: str, timeout: float = TIMEOUT_S) -> tuple[Verdict, str]:
    """(verdict, login): GitHub's answer on the account itself, no repository needed."""
    try:
        resp = _get(token, '/user', timeout=timeout)
    except HostUnreached as exc:
        return Verdict(False, (), f'Could not reach GitHub ({exc}).', unreached=True), ''
    if resp.status_code == 401:
        return Verdict(False, (), REFUSED, expired=True), ''
    if resp.status_code >= 500:
        return Verdict(
            False, (), f'GitHub did not answer ({resp.status_code}).', unreached=True
        ), ''
    if resp.status_code != 200:
        return Verdict(False, (), f'GitHub refused this token ({resp.status_code}).'), ''
    header = resp.headers.get('X-OAuth-Scopes', '')
    scopes = tuple(s.strip() for s in header.split(',') if s.strip())
    login = (resp.json() or {}).get('login') or ''
    if scopes and REQUIRED_SCOPE not in scopes:
        return Verdict(False, scopes, NO_REPO_SCOPE), login
    return Verdict(True, scopes, ''), login


def repos(token: str, via: str, timeout: float = TIMEOUT_S) -> list[dict]:
    """Every repository the connection reaches: [{full_name, private, push}].
    Raises HostRefused when GitHub no longer accepts the token, HostUnreached otherwise."""
    if via == 'app':
        from agentbuilder.github_app import GitHubTokenRevoked, granted_repositories

        try:
            return granted_repositories(token)[1]
        except GitHubTokenRevoked:
            raise HostRefused(REFUSED) from None
        except Exception as exc:
            raise HostUnreached(type(exc).__name__) from None
    out = []
    for page in range(1, MAX_PAGES + 1):
        resp = _get(
            token, '/user/repos', {'per_page': PER_PAGE, 'page': page, 'sort': 'pushed'}, timeout
        )
        if resp.status_code == 401:
            raise HostRefused(REFUSED)
        if resp.status_code != 200:
            raise HostUnreached(f'repos_{resp.status_code}')
        batch = resp.json() or []
        out.extend(
            {
                'full_name': r.get('full_name') or '',
                'private': bool(r.get('private')),
                'push': bool((r.get('permissions') or {}).get('push')),
            }  # fmt: skip
            for r in batch
        )
        if len(batch) < PER_PAGE:
            break
    return out


def repo(token: str, full_name: str, timeout: float = TIMEOUT_S) -> tuple[str, Verdict]:
    """(GitHub's own name for it, push verdict) for one repository, in one call.
    LookupError when the token cannot see it; HostRefused when GitHub refuses the token."""
    try:
        resp = _get(token, f'/repos/{full_name}', timeout=timeout)
    except HostUnreached as exc:
        return full_name, Verdict(False, (), f'Could not reach GitHub ({exc}).', unreached=True)
    if resp.status_code == 401:
        raise HostRefused(REFUSED)
    if resp.status_code >= 500:
        return full_name, Verdict(
            False, (), f'GitHub did not answer ({resp.status_code}).', unreached=True
        )
    if resp.status_code != 200:
        raise LookupError(NOT_REACHED)
    data = resp.json() or {}
    name = data.get('full_name') or full_name
    if (data.get('permissions') or {}).get('push'):
        return name, Verdict(True, (), '')
    return name, Verdict(False, (), f'Token lacks push access to {name}.', denied=True)


def on_disconnect(owner_ids, tokens) -> None:
    """Forget the GitHub App grants `tokens` came from, unless another connection of the same
    owners still holds one."""
    from agentbuilder.models import Connection

    from ..models import GitHubAccount

    key = row_for(INTEGRATION, KIND).secret_key
    held = {
        (r.secret_config or {}).get(key) or ''
        for r in Connection.objects.filter(integration=INTEGRATION, owner_id__in=owner_ids)
    }  # fmt: skip
    for account in GitHubAccount.objects.filter(user_id__in=owner_ids):
        if account.token in tokens and account.token not in held:
            account.delete()


def repo_access(token: str, full_name: str) -> Verdict:
    """Whether the token can push to `full_name`."""
    return _github_repo_access(token, full_name, ())


def web_url(full_name: str) -> str:
    return f'https://github.com/{full_name}'
