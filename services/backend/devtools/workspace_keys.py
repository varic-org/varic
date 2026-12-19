"""A workspace's model keys (CONTRACT.md D3): list them by name, save one, remove one.

What every project in the workspace spends when it holds no key of that provider, and what
work with no project spends. Any active member manages them: the keys serve everyone in the
workspace. Anthropic's API key and Claude subscription token are an identity, so they land on
a workspace `Connection` (`project` NULL); the other vendors on `WorkspaceCredential`. Never
read back: the answer names providers, never a key.
"""

from __future__ import annotations

import httpx
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from agents_core import login as logins
from agents_core import models as agent_models
from credentials_core import (
    ANTHROPIC,
    ANTHROPIC_API_KEY,
    ANTHROPIC_SUBSCRIPTION,
    GITHUB,
    GITHUB_PAT,
    UNCHECKED,
    record_state,
    stamps,
    unasked,
    vendor_keys,
)
from credentials_core.provenance import VALIDATION_ERROR

from . import github_probe, providers
from .credresolve import (
    WORKSPACE,
    clear_one_secret,
    clear_secret,
    github_token_for,
    resolved_keys,
    subscription_token_for,
    write_secret,
)
from .credresolve.store import preferred_rows
from .models import WorkspaceCredential, WorkspaceMembership

KEYED = providers.keyed()
#: The provider name a Claude subscription token is saved and removed under.
SUBSCRIPTION = providers.SUBSCRIPTION
LABELS = {**{p: providers.label(p) for p in KEYED},
          SUBSCRIPTION: providers.method(ANTHROPIC, SUBSCRIPTION)['label']}  # fmt: skip


def can_edit(user, workspace) -> bool:
    return WorkspaceMembership.objects.filter(
        workspace=workspace, user=user, status=WorkspaceMembership.Status.ACTIVE
    ).exists()


def out(user, workspace) -> dict:
    """Names only: a saved key is never read back."""
    saved = {p for p, (_, whose) in resolved_keys(None, workspace=workspace).items()
             if whose == WORKSPACE}  # fmt: skip
    if subscription_token_for(None, workspace=workspace):
        saved.add(SUBSCRIPTION)
    return {
        'workspace': workspace.name if workspace else '',
        'can_edit': bool(workspace) and can_edit(user, workspace),
        # Whether a Claude subscription token may be saved here at all (the desktop app).
        'subscription_store': bool(settings.MODEL_ACCESS_SUBSCRIPTION_STORE),
        'keys': [{'provider': p, 'label': LABELS[p]} for p in (*KEYED, SUBSCRIPTION) if p in saved],
    }


def _guard(user, workspace):
    if workspace is None or not can_edit(user, workspace):
        raise PermissionError('Only a member of the workspace can change its model keys.')


def _check(provider: str, key: str) -> None:
    """ValueError when the vendor refuses `key`. A check that cannot reach the vendor (network,
    5xx) raises nothing: the key is stored unverified, by design -- a vendor outage never blocks
    a save, and Check now asks again."""
    if providers.BY_ID[provider]['live_models']:
        # Its model listing is public and proves nothing of a key: ask what the key itself is.
        if vendor_keys.check(provider, key)['ok'] is False:
            raise ValueError(f'{LABELS[provider]} refused that key.')
        return
    try:
        agent_models.fetch(logins.from_key(provider, key))
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in (401, 403):
            raise ValueError(f'{LABELS[provider]} refused that key.') from None
    except (httpx.HTTPError, KeyError, NotImplementedError):
        pass


def check(user, workspace, provider: str, key: str) -> str:
    """Everything `save` refuses, the vendor's own check included: the key to `write`."""
    _guard(user, workspace)
    key = str(key or '').strip()
    if provider not in (*KEYED, SUBSCRIPTION) or not key:
        raise ValueError('Pick a provider and paste its API key.')
    if provider != SUBSCRIPTION:
        _check(provider, key)
    elif not settings.MODEL_ACCESS_SUBSCRIPTION_STORE:
        raise ValueError('This server does not store Claude subscription tokens.')
    return key


def write(user, workspace, provider: str, key: str) -> None:
    """A key `check` passed: DB writes only, so a caller's transaction holds no network call."""
    _forget_check(workspace, provider)
    if provider == SUBSCRIPTION:
        write_secret(None, ANTHROPIC, key, ANTHROPIC_SUBSCRIPTION, workspace=workspace, owner=user)
    elif provider == ANTHROPIC:
        write_secret(None, ANTHROPIC, key, workspace=workspace, owner=user)
    else:
        row = WorkspaceCredential.of(workspace, create=True)
        row.extra_provider_keys = {**row.extra_provider_keys, provider: key}
        row.save()


def save(user, workspace, provider: str, key: str) -> dict:
    """One key for the whole workspace, checked with its vendor first."""
    write(user, workspace, provider, check(user, workspace, provider, key))
    return out(user, workspace)


def _forget_check(workspace, provider: str) -> None:
    """A check speaks for the key it checked: a new or removed key has none yet."""
    row = WorkspaceCredential.of(workspace)
    if row is not None and provider in row.provider_checks:
        row.provider_checks = {k: v for k, v in row.provider_checks.items() if k != provider}
        row.save(update_fields=['provider_checks'])


def recheck(user, workspace, provider: str) -> dict:
    """Check now: ask the vendor whether the workspace's own key still works and keep the
    answer -- {ok, at, error}, what `providers.view` reads `refused` from."""
    _guard(user, workspace)
    key, whose = resolved_keys(None, workspace=workspace).get(provider, ('', ''))
    if provider not in vendor_keys.VENDORS or whose != WORKSPACE:
        raise ValueError(f'This workspace holds no {providers.label(provider)} key.')
    stamp = vendor_keys.check(provider, key)
    with transaction.atomic():
        row = WorkspaceCredential.objects.select_for_update().get(
            pk=WorkspaceCredential.of(workspace, create=True).pk
        )
        # The vendor took its time: a key replaced or removed meanwhile is not the one asked about.
        if resolved_keys(None, workspace=workspace).get(provider, ('', ''))[0] == key:
            row.provider_checks = {**row.provider_checks, provider: stamp}
            row.save(update_fields=['provider_checks'])
    return stamp


def remove(user, workspace, provider: str) -> dict:
    _guard(user, workspace)
    _forget_check(workspace, provider)
    if provider in (SUBSCRIPTION, ANTHROPIC):
        # One secret off the row, the other kept; a row left holding nothing goes.
        kind = ANTHROPIC_SUBSCRIPTION if provider == SUBSCRIPTION else ANTHROPIC_API_KEY
        clear_one_secret(None, ANTHROPIC, kind, workspace=workspace)
    elif (row := WorkspaceCredential.of(workspace)) is not None:
        row.extra_provider_keys = {
            k: v for k, v in row.extra_provider_keys.items() if k != provider
        }
        row.save()
    return out(user, workspace)


#: Hosted keeps the team's GitHub only (Integrations); a person's own stays on their computer.
MY_GITHUB_HERE = ('Your own GitHub is kept on your own computer: connect it in the Varic '
                  'desktop app under Settings, This computer.')  # fmt: skip


#: Seconds GitHub gets while the person waits, under the app's own 10 s limit on a request.
READ_S, SAVE_S = 4, 8


def my_github(user, workspace) -> dict:
    """The person's own GitHub on this computer: connected or not, its check `state` as an
    Integrations row has it, and the `error` of a refusal; never the token. One not checked yet
    is asked again here; `error` then says what GitHub answered, '' when it could not be reached."""
    _mine(user, workspace)
    return _my_github(workspace)


def _my_github(workspace, ask=True) -> dict:
    token = github_token_for(None, workspace=workspace)
    if not token:
        return {'connected': False, 'state': '', 'error': ''}
    rows = preferred_rows(None, GITHUB, workspace)
    config, unsaid = (rows[0].public_config if rows else None) or {}, ''
    if ask and rows and record_state(config) == UNCHECKED:
        config, unsaid = _asked_again(workspace, rows[0], token)
    return {'connected': True, 'state': record_state(config),
            'error': unsaid or config.get(VALIDATION_ERROR) or ''}  # fmt: skip


#: GitHub answered with neither a yes nor a no: a 403 (a rate limit, an organization's approval
#: missing) or an error of its own. The token is kept, and not called refused.
NOT_SAID = ('GitHub answered, but would not check the token. It may be busy, or the token may need '
            'your organization’s approval.')  # fmt: skip


def _asked_again(workspace, row, token) -> tuple[dict, str]:
    """(the row's config, NOT_SAID or ''). Recorded: a yes, GitHub no longer knowing the token, and
    a token without the access it needs, as a save refuses it."""
    verdict = github_probe.probe(workspace.id, GITHUB_PAT, token, repo_optional=True, within=READ_S)
    if verdict.unreached:
        return row.public_config or {}, ''
    said = verdict.ok or verdict.expired or verdict.denied or verdict.scopes
    if not (said or verdict.scopes is None):
        return row.public_config or {}, NOT_SAID
    with transaction.atomic():
        now = type(row).objects.select_for_update().filter(pk=row.pk).first()
        # GitHub took its time: a token replaced or removed meanwhile is not the one asked about.
        if now is None or github_token_for(None, workspace=workspace) != token:
            return (now.public_config if now else None) or {}, ''
        now.public_config = {**(now.public_config or {}), **stamps(verdict, timezone.now().isoformat())}  # fmt: skip
        now.save(update_fields=['public_config'])
    return now.public_config, ''


def save_my_github(user, workspace, token: str) -> dict:
    _mine(user, workspace)
    token = str(token or '').strip()
    if not token:
        raise ValueError('Paste a GitHub token.')
    verdict = github_probe.probe(workspace.id, GITHUB_PAT, token, repo_optional=True, within=SAVE_S)
    if verdict is not None and not verdict.unreached and not verdict.ok:
        raise ValueError(f'GitHub refused that token. {verdict.error}'.strip())
    row = write_secret(None, GITHUB, token, workspace=workspace, owner=user)
    # Kept unasked (GitHub could not be reached) reads as not checked, never as refused.
    row.public_config = (
        unasked(row.public_config)
        if verdict is None or verdict.unreached
        else {**(row.public_config or {}), **stamps(verdict, timezone.now().isoformat())}
    )
    row.save(update_fields=['public_config'])
    return _my_github(workspace, ask=False)


def remove_my_github(user, workspace) -> dict:
    _mine(user, workspace)
    clear_secret(None, GITHUB, workspace=workspace)
    return my_github(user, workspace)


def _mine(user, workspace):
    if not settings.PERSONAL_LOGINS_STORE:
        raise ValueError(MY_GITHUB_HERE)
    _guard(user, workspace)
