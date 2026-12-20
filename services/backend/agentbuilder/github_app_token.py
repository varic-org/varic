"""The GitHub App acting as ITSELF: its signed identity, its installation on one repository,
and a short-lived token for that repository alone.

The other half of `github_app.py`, which is the App acting for a person. A LEAF like it: it
reads settings and calls github.com, and knows nothing about projects or who may ask. Whoever
calls `mint` must already have proved the caller may push to the repository
(`devtools.varic_github`): the App is installed for many customers and will say yes to any.

Nothing here logs or raises with a key, a signed assertion or a token in it.
"""

import base64
import json
import time

import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from django.conf import settings

from .github_app import _auth_headers
from .integrations.github import GITHUB_API

_TIMEOUT = 8

#: What opening a pull request needs. The REST route asks for `pull_requests: write` alone;
#: `gh pr create` also reads the repository's branches, which takes `contents: read` unless
#: the repository is public. The branch itself is pushed with the connected token, never this one.
PERMISSIONS = {'contents': 'read', 'pull_requests': 'write'}


class AppNotConfigured(Exception):
    """This server has no App id or no usable private key."""


class NotInstalled(Exception):
    """The App is not installed on the repository, or its installation is suspended."""


class NotPermitted(Exception):
    """The installation does not grant what opening a pull request needs."""


class GitHubUnavailable(Exception):
    """GitHub could not be asked, or answered with something unusable."""


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode()


def _private_key():
    pem = (settings.GITHUB_APP_PRIVATE_KEY or '').strip().replace('\\n', '\n')
    if not pem:
        raise AppNotConfigured('no private key')
    try:
        key = serialization.load_pem_private_key(pem.encode(), password=None)
    except (ValueError, TypeError):
        key = None
    if not isinstance(key, rsa.RSAPrivateKey):
        raise AppNotConfigured('GITHUB_APP_PRIVATE_KEY is not an RSA private key in PEM form')
    return key


def app_jwt() -> str:
    """The App's own signed assertion (RS256), good for nine minutes: GitHub refuses more than
    ten, and the start is set a minute back for a clock that runs fast."""
    issuer = settings.GITHUB_APP_ID or settings.GITHUB_CLIENT_ID
    if not issuer:
        raise AppNotConfigured('no App id')
    key = _private_key()
    now = int(time.time())
    claims = {'iat': now - 60, 'exp': now + 540, 'iss': str(issuer)}
    signed = '.'.join(
        _b64(json.dumps(part, separators=(',', ':')).encode())
        for part in ({'alg': 'RS256', 'typ': 'JWT'}, claims)
    )
    return f'{signed}.{_b64(key.sign(signed.encode(), padding.PKCS1v15(), hashes.SHA256()))}'


def _call(method: str, path: str, **kwargs) -> tuple[int, dict]:
    headers = _auth_headers(app_jwt())
    try:
        resp = requests.request(
            method, f'{GITHUB_API}{path}', headers=headers, timeout=_TIMEOUT, **kwargs
        )
        body = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise GitHubUnavailable(type(exc).__name__) from None
    return resp.status_code, body if isinstance(body, dict) else {}


def installation_for(full_name: str) -> int:
    """The id of the App's installation that covers `full_name` and may open pull requests."""
    status, body = _call('GET', f'/repos/{full_name}/installation')
    if status == 404 or body.get('suspended_at'):
        raise NotInstalled(full_name)
    if status != 200 or not isinstance(body.get('id'), int):
        raise GitHubUnavailable(f'installation_{status}')
    granted = body.get('permissions') or {}
    if granted.get('pull_requests') != 'write' or granted.get('contents') not in ('read', 'write'):
        raise NotPermitted(full_name)
    return body['id']


def settings_page_for(owner: str) -> str:
    """GitHub's page for the App's installation on this account, where its repositories are
    chosen; '' when the App is not on the account."""
    status, body = _call('GET', f'/users/{owner}/installation')
    if status == 404:
        return ''
    page = body.get('html_url') or ''
    if status != 200 or not page.startswith('https://github.com/'):
        raise GitHubUnavailable(f'account_installation_{status}')
    return page


def mint(installation_id: int, repo_id: int) -> str:
    """A one-hour token for the ONE repository `repo_id`, with `PERMISSIONS` and nothing else.
    By id, so a rename between the proof and the mint cannot point it at another repository."""
    status, body = _call(
        'POST',
        f'/app/installations/{installation_id}/access_tokens',
        json={'repository_ids': [repo_id], 'permissions': PERMISSIONS},
    )
    token = body.get('token')
    if status != 201 or not isinstance(token, str) or not token:
        raise GitHubUnavailable(f'mint_{status}')
    if [r.get('id') for r in body.get('repositories') or [{'id': repo_id}]] != [repo_id]:
        raise GitHubUnavailable('mint_scope')
    return token
