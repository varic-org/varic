"""A workspace's code host connections: status, token save, check, connect, disconnect.

One connection per host per workspace (`Connection`, `project` NULL). Only an admin or owner
connects, saves a token or disconnects (`manage`); any member reads and checks. Everything
host-specific (messages, API calls, what a disconnect also forgets) is the host module's.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta

from django.db import close_old_connections, connections, transaction
from django.utils import timezone

from credentials_core import (
    LOGIN,
    REPO_COUNT,
    VALIDATED_AT,
    VALIDATION_ERROR,
    VIA,
    Verdict,
    record_state,
    row_for,
    stamps,
    unasked,
)

from ..credresolve import token_for, write_secret
from ..credresolve.store import preferred_rows
from ..models import Project, Workspace, WorkspaceMembership
from ..runner_tokens import ADMIN_ROLES
from . import HOSTS, HostRefused, HostUnreached

#: Seconds the host gets while a person waits.
READ_S, SAVE_S = 4, 8
#: An account verdict, or a repository list, older than this is asked again on read.
STALE = timedelta(hours=1)
#: The repository list kept on the connection, and when it was read. Never served raw.
REPOS, REPOS_AT = 'repos_listed', 'repos_listed_at'
CACHE_KEYS = frozenset({REPOS, REPOS_AT})
logger = logging.getLogger('varic.devtools')


def host_or_404(host: str):
    from ninja.errors import HttpError

    if host not in HOSTS:
        raise HttpError(404, 'Unknown code host.')
    return HOSTS[host]


def can_manage(user, workspace) -> bool:
    return WorkspaceMembership.objects.filter(
        workspace=workspace, user=user, status=WorkspaceMembership.Status.ACTIVE,
        role__in=ADMIN_ROLES,
    ).exists()  # fmt: skip


def manage(request, workspace) -> None:
    """403 unless the caller is an admin or owner of `workspace`."""
    from ..api.core_projects import _workspace_admin_or_403

    _workspace_admin_or_403(request, workspace.id)


def manage_integration(request, integration, workspace) -> None:
    """`manage` when `integration` is a code host's: only an admin or owner writes one, and a
    code host connection always belongs to a workspace."""
    if not any(m.INTEGRATION == integration for m in HOSTS.values()):
        return
    if workspace is None:
        from ninja.errors import HttpError

        raise HttpError(403, 'A code host connection belongs to a workspace.')
    manage(request, workspace)


def row_of(workspace, mod):
    rows = preferred_rows(None, mod.INTEGRATION, workspace)
    return rows[0] if rows else None


def token_of(row, mod) -> str:
    if row is None:
        return ''
    key = row_for(mod.INTEGRATION, mod.KIND).secret_key
    return (row.secret_config or {}).get(key) or ''


def acting_token(workspace, host: str, project=None) -> str:
    """The token a run in `workspace` (or `project`) acts with: '' when none or turned off."""
    return token_for(project, HOSTS[host].INTEGRATION, workspace=workspace) or ''


def connected_token(workspace, mod) -> str:
    """The workspace connection's token, or ValueError saying why there is none."""
    row = row_of(workspace, mod)
    token = token_of(row, mod)
    if not token:
        raise ValueError(mod.NOT_CONNECTED)
    if not row.enabled:
        raise ValueError(mod.TURNED_OFF)
    return token


def _stamp(workspace, mod, token, verdict, **facts) -> None:
    """Record `verdict` and `facts` on the row still holding `token`; no write when nothing
    changes."""
    with transaction.atomic():
        row = row_of(workspace, mod)
        if row is None or token_of(row, mod) != token:
            return
        row = type(row).objects.select_for_update().get(pk=row.pk)
        before = row.public_config or {}
        config = before
        if verdict is not None:
            config = (
                unasked(config)
                if verdict.unreached
                else {**config, **stamps(verdict, timezone.now().isoformat())}
            )
        config = {**config, **{k: v for k, v in facts.items() if v is not None}}
        if config != before:
            row.public_config = config
            row.save(update_fields=['public_config'])


def _older_than_stale(at) -> bool:
    try:
        return not at or timezone.now() - datetime.fromisoformat(at) > STALE
    except (TypeError, ValueError):
        return True


def _stale(config) -> bool:
    if record_state(config) == 'unchecked':
        return True
    at = config.get(VALIDATED_AT)
    return bool(at) and _older_than_stale(at)


def _live_projects(workspace, host):
    live = Project.objects.filter(workspace=workspace, deleted_at__isnull=True, repo_host=host)
    return live.exclude(github_repo='')


def _project_repos(workspace, host) -> dict:
    """{lower full name: [(project name, reachable, full name)]} for the live projects."""
    out = {}
    for name, repo, ok in _live_projects(workspace, host).values_list(
        'name', 'github_repo', 'repo_reachable'
    ):
        out.setdefault(repo.lower(), []).append((name, ok, repo))
    return out


def _repo_rows(listed, used, via) -> list[dict]:
    rows, seen = [], set()
    owners = {r['full_name'].split('/')[0].lower() for r in listed}
    for r in listed:
        key = r['full_name'].lower()
        seen.add(key)
        users = used.get(key, [])
        gone = any(not ok for _, ok, _ in users)
        rows.append({**r, 'used_by': [n for n, _, _ in users], 'problem': 'gone' if gone else ''})
    for key, users in used.items():
        if key in seen:
            continue
        name = users[0][2]
        install = via == 'app' and name.split('/')[0].lower() not in owners
        rows.append({'full_name': name, 'private': True, 'push': False,
                     'used_by': [n for n, _, _ in users],
                     'problem': 'install' if install else 'gone'})  # fmt: skip
    return rows


def _listing(workspace, mod, token, via, config, fresh: bool) -> tuple[list, str]:
    """(repositories, error): the list kept on the row while under `STALE`, else asked."""
    if not fresh and not _older_than_stale(config.get(REPOS_AT)) and REPOS in config:
        return config[REPOS], ''
    try:
        listed = mod.repos(token, via, timeout=READ_S)
    except HostRefused as exc:
        _stamp(workspace, mod, token, Verdict(False, (), str(exc), expired=True))
        return [], ''
    except HostUnreached:
        return config.get(REPOS) or [], mod.UNREACHED
    _stamp(workspace, mod, token, None, **{
        REPOS: listed, REPOS_AT: timezone.now().isoformat(), REPO_COUNT: len(listed),
    })  # fmt: skip
    return listed, ''


def one(user, workspace, host: str, *, repos: bool = True, fresh: bool = False) -> dict:
    """The connection as every surface reads it. `repos` False skips the repository list;
    `fresh` asks the host again whatever is kept."""
    mod = HOSTS[host]
    row = row_of(workspace, mod)
    token = token_of(row, mod)
    out = {
        'host': host, 'label': mod.LABEL, 'connected': bool(token), 'via': '', 'login': '',
        'connected_by': '', 'state': '', 'error': '', 'checked_at': None, 'repos': [],
        'repos_error': '', 'can_manage': can_manage(user, workspace),
        'app_available': mod.app_available(), 'enabled': True, 'connection_id': None,
    }  # fmt: skip
    if not token:
        return out
    config = row.public_config or {}
    via = config.get(VIA) or mod.via_of(token)
    out['connection_id'] = row.pk
    if not row.enabled:
        return {**out, 'enabled': False, 'via': via, 'login': config.get(LOGIN) or '',
                'error': mod.TURNED_OFF}  # fmt: skip
    if fresh or _stale(config):
        verdict, login = mod.account(token, timeout=READ_S)
        _stamp(workspace, mod, token, verdict, **{LOGIN: login or None, VIA: via})
    listed, repos_error = [], ''
    if repos:
        row.refresh_from_db()
        listed, repos_error = _listing(workspace, mod, token, via, row.public_config or {}, fresh)
    row.refresh_from_db()
    config = row.public_config or {}
    owner = row.owner
    return {
        **out,
        'via': via,
        'login': config.get(LOGIN) or '',
        'connected_by': (owner.get_full_name() or owner.username) if owner else '',
        'state': record_state(config),
        'error': config.get(VALIDATION_ERROR) or '',
        'checked_at': config.get(VALIDATED_AT),
        'repos': _repo_rows(listed, _project_repos(workspace, host), via) if repos else [],
        'repos_error': repos_error,
    }


def status(user, workspace, *, repos: bool = True) -> list[dict]:
    return [one(user, workspace, host, repos=repos) for host in HOSTS]


def _connected(user, workspace, host: str, token: str, verdict, **facts) -> dict:
    """Save `token` as the workspace's connection to `host` and re-check its projects."""
    mod = HOSTS[host]
    write_secret(None, mod.INTEGRATION, token, workspace=workspace, owner=user)
    _stamp(workspace, mod, token, verdict, **facts)
    retry_copies(workspace)
    recheck_projects_later(workspace, host)
    return one(user, workspace, host, fresh=True)


def save_token(user, workspace, host: str, token: str) -> dict:
    """Check `token` against the account, then save it as the workspace's connection.
    ValueError when the host refuses it; saved as not checked when it cannot be reached."""
    mod = HOSTS[host]
    token = str(token or '').strip()
    if not token:
        raise ValueError('Paste a personal access token.')
    verdict, login = mod.account(token, timeout=SAVE_S)
    if not verdict.ok and not verdict.unreached:
        raise ValueError(verdict.error)
    return _connected(
        user, workspace, host, token, verdict, **{LOGIN: login or None, VIA: mod.via_of(token)}
    )


def use_grant(user, workspace, host: str, token: str, login: str) -> dict:
    """Make a host app grant the workspace's connection to `host`."""
    return _connected(
        user, workspace, host, token, Verdict(True, (), ''), **{LOGIN: login or None, VIA: 'app'}
    )


def check(user, workspace, host: str) -> dict:
    """Check now: ask the host about the stored token and its repositories again."""
    connected_token(workspace, HOSTS[host])
    return one(user, workspace, host, fresh=True)


def affected(workspace, host: str) -> int:
    return _live_projects(workspace, host).count()


def recheck_projects(workspace_id: int, host: str) -> None:
    """Ask the host about every project's repository again: the connection changed."""
    from ..api.core_credentials_github import revalidate_repo

    workspace = Workspace.objects.filter(pk=workspace_id).first()
    if workspace is None:
        return
    for project in _live_projects(workspace, host):
        revalidate_repo(project)


def _in_background(fn, *args) -> None:
    def work():
        close_old_connections()
        try:
            fn(*args)
        except Exception as exc:
            logger.warning('[code-hosts] project re-check failed: %s', type(exc).__name__)
        finally:
            connections.close_all()

    threading.Thread(target=work, name='varic-repo-recheck', daemon=True).start()


def recheck_projects_later(workspace, host: str) -> None:
    workspace_id = workspace.id
    transaction.on_commit(lambda: _in_background(recheck_projects, workspace_id, host))


def disconnect(workspace, host: str) -> int:
    """Remove the workspace's connection; the host forgets what it came from. -> the number
    of projects that used it. Their repositories read as not connected until it is back."""
    mod = HOSTS[host]
    count = affected(workspace, host)
    rows = list(preferred_rows(None, mod.INTEGRATION, workspace))
    tokens = {token_of(r, mod) for r in rows} - {''}
    owners = {r.owner_id for r in rows}
    for r in rows:
        r.delete()
    _live_projects(workspace, host).update(
        repo_checked_at=None, repo_check_error='', repo_reachable=True
    )
    if tokens:
        mod.on_disconnect(owners, tokens)
    return count


def lookup(workspace, host: str, full_name: str, project=None) -> tuple[str, Verdict]:
    """(the host's own name for `full_name`, push verdict) through the connection.
    ValueError when not connected or turned off; LookupError when it cannot see it."""
    mod = HOSTS[host]
    token = acting_token(workspace, host, project) or connected_token(workspace, mod)
    try:
        return mod.repo(token, full_name, timeout=SAVE_S)
    except HostRefused as exc:
        return full_name, Verdict(False, (), str(exc), expired=True)


def check_repo(workspace, host: str, full_name: str) -> dict:
    """Whether the connection can push to `full_name`, which it must reach:
    {full_name, state: 'ok' | 'refused' | 'unchecked', error}."""
    name, verdict = lookup(workspace, host, full_name)
    return repo_answer(name, verdict, host)


def repo_answer(full_name, verdict, host: str = '') -> dict:
    state = 'unchecked' if verdict.unreached else 'ok' if verdict.ok else 'refused'
    label = HOSTS[host].LABEL if host in HOSTS else 'the code host'
    error = (
        ''
        if verdict.ok or verdict.unreached
        else verdict.error
        if verdict.expired
        else f'Varic can’t push to {full_name}. Give the connection write access to it on {label}.'
    )
    return {'full_name': full_name, 'state': state, 'error': error}


def retry_copies(workspace) -> None:
    """The workspace's connection changed: every live project whose box copy failed tries
    again."""
    from .. import box_move

    for project in Project.objects.filter(workspace=workspace, deleted_at__isnull=True):
        box_move.retry_copy(project)
