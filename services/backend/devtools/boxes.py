"""A workspace's boxes: mint one, hand out an install command, enroll a server, rotate.

A plain module, `host_work.py`'s reason: the project-create path, the routes and the tests
all need the same rules, and none of them should need ninja to reach them.

**Two secrets, never confused.** The INSTALL token (`vbx_…`) is what an admin copies: single
use, 24 hours, and it buys one enroll. The BOX token (`vbh_…`) is minted AT enroll and goes
only to the server that enrolled. Both are stored as sha256 -- the control plane compares them
and never needs one back, which is why this is `hashlib` and not `crypto.py`.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import BoxInstallToken, HostWork, Project, WorkerHost, Workspace, WorkspaceMembership

#: What an auto-minted box accepts. Two at once: setup and a rulebook scan for one fresh
#: project should not queue behind each other on a machine that can easily run both. Agent
#: turns too: a cloud project's agents run on its box (`devtools/agents.py`).
AUTO_KINDS = [
    HostWork.Kind.SETUP,
    HostWork.Kind.RULEBOOK_SCAN,
    HostWork.Kind.AGENTS,
]
AUTO_MAX_CONCURRENT = 2

ADMIN_ROLES = (WorkspaceMembership.Role.OWNER, WorkspaceMembership.Role.ADMIN)

PREFIX_LEN = 12

_INSTALL_SH = Path(__file__).with_name('box_install.sh')
_CTL_SH = Path(__file__).with_name('box_ctl.sh')
#: What `varic-box` does on a box, each also served as /box/<verb>.sh.
CTL_VERBS = ('status', 'restart', 'uninstall')

INSTALL_USED = 'This install command was already used. Get a new command and run that one.'
INSTALL_EXPIRED = (
    'This install command expired (they last 24 hours). Get a new command and run that one.'
)
INSTALL_UNKNOWN = 'This install command is not one varic issued. Copy it again from varic.'
INSTALL_REVOKED = (
    'The person who copied this install command is no longer a workspace admin. Ask an admin '
    'for a new command.'
)
INSTALL_REPLACED = (
    'This install command was replaced by a newer one (someone pressed "Get a new command"). '
    'Copy the command varic shows now and run that.'
)


NOT_A_SERVER = (
    '"This computer" is how Varic reads the folders of projects on this machine. It is not '
    'a server: it has no install command and cannot be a default worker.'
)

LOCAL_ADDS_NO_SERVER = (
    'Projects in this workspace run on this computer. Add a worker to a cloud workspace instead.'
)
NEVER_CONNECTED = 'This worker has never connected. Run its install command on a server first.'


class NotAServer(Exception):
    """Asked of "This computer" what only a server box can do."""


#: What the install script reads instead of the sentence: `used` on a server this deployment
#: already linked is a re-run after a failed install, and it repairs rather than refuses.
_REFUSAL_CODES = {
    INSTALL_USED: 'used',
    INSTALL_EXPIRED: 'expired',
    INSTALL_UNKNOWN: 'unknown',
    INSTALL_REPLACED: 'replaced',
    INSTALL_REVOKED: 'revoked',
}


class EnrollRefused(Exception):
    """Said to the server running the install, in a sentence it can print."""

    @property
    def code(self) -> str:
        return _REFUSAL_CODES[str(self)]


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _unique_name(workspace_id, wanted: str, exclude_id=None) -> str:
    taken = set(
        WorkerHost.objects.filter(workspace_id=workspace_id)
        .exclude(pk=exclude_id)
        .values_list('name', flat=True)
    )
    name, n = wanted, 2
    while name in taken:
        name, n = f'{wanted}-{n}', n + 1
    return name


def create_box(workspace, **fields) -> WorkerHost:
    """A new, not-yet-enrolled box in `workspace`. Never the default until it connects
    (`enroll`): a default nobody ever connected strands every new project and agent."""
    fields.setdefault('work_kinds', list(AUTO_KINDS))
    fields.setdefault('max_concurrent', AUTO_MAX_CONCURRENT)
    count = WorkerHost.objects.filter(workspace=workspace).count()
    return WorkerHost.objects.create(
        workspace=workspace, name=_unique_name(workspace.id, f'worker-{count + 1}'), **fields
    )


def _servers(workspace):
    """The workspace's boxes that are servers. "This computer" (`local_box.py`) is not one:
    it reads as online always and takes only setup for its own projects, so it must never be
    picked to hold a project's work or shown where a server is managed."""
    return WorkerHost.objects.filter(workspace=workspace, this_computer=False)


def servers(workspace):
    """The boxes a person sees and manages as servers, in the order they were added."""
    return _servers(workspace).order_by('id')


def repoint_default(workspace) -> None:
    """A default that is gone or offline strands every new project on a dead box: when another
    box is online, the freshest online one becomes the default (real box, 2026-09-27)."""
    from . import box_code
    from .readiness import seen_at

    workspace.refresh_from_db(fields=['default_box'])
    current = workspace.default_box
    if current is not None and box_code.online(current):
        return
    live = [
        h
        for h in _servers(workspace).filter(enabled=True).exclude(pk=workspace.default_box_id)
        if box_code.online(h)
    ]
    if live:
        workspace.default_box = max(live, key=lambda h: seen_at(h) or _NEVER)
        type(workspace).objects.filter(pk=workspace.pk).update(default_box=workspace.default_box)


def box_arrived(box_id: int) -> None:
    """A box's channel came up: it may be the live box its workspace's default should be."""
    host = WorkerHost.objects.filter(pk=box_id).select_related('workspace').first()
    if host is not None and host.workspace is not None:
        repoint_default(host.workspace)


def ensure_workspace_box(workspace) -> WorkerHost:
    """The workspace's default box, else its first box, minting one if it has none. Idempotent.
    A new project lands on a live box when the workspace has one (`repoint_default`); a box
    that never connected is landed on but not made the default."""
    repoint_default(workspace)
    with transaction.atomic():
        type(workspace).objects.select_for_update().filter(pk=workspace.pk).first()
        workspace.refresh_from_db(fields=['default_box'])
        if workspace.default_box_id is not None:
            return workspace.default_box
        first = _servers(workspace).order_by('id').first()
        if first is not None:
            if first.token_hash:
                workspace.default_box = first
                workspace.save(update_fields=['default_box'])
            return first
        return create_box(workspace)


def set_project_box(project, box: WorkerHost) -> None:
    """Point a BOXLESS project at one of ITS workspace's boxes, and queue its code onto it. The
    caller has already proved the box is in that workspace; this asserts it rather than
    trusting a caller that forgot. A project that already has a box moves (`box_move.start`)."""
    from . import box_move

    if box.workspace_id != project.workspace_id:
        raise ValueError('a project can only use a worker in its own workspace')
    Project.objects.filter(pk=project.pk).update(box=box)
    project.box = box
    box_move.ensure_code(project)


def _new_token(kind: str) -> str:
    return f'{kind}_{secrets.token_hex(30 if kind == "vbh" else 16)}'


def mint_install_token(host: WorkerHost, user=None) -> tuple[BoxInstallToken, str]:
    """A fresh single-use install token for `host` -- "Get a new command". Any unused earlier
    one is REPLACED (kept, so a server running it hears why it no longer works), so only the
    command on screen now works."""
    from .crypto import encrypt

    if host.this_computer:
        raise NotAServer(NOT_A_SERVER)
    plaintext = _new_token('vbx')
    with transaction.atomic():
        BoxInstallToken.objects.filter(
            host=host, used_at__isnull=True, replaced_at__isnull=True
        ).update(replaced_at=timezone.now(), sealed=None)
        row = BoxInstallToken.objects.create(
            workspace_id=host.workspace_id,
            host=host,
            token_hash=hash_token(plaintext),
            prefix=plaintext[:PREFIX_LEN],
            created_by=user,
            sealed=encrypt(plaintext),
        )
    return row, plaintext


def current_install_token(host: WorkerHost, user=None) -> tuple[BoxInstallToken, str]:
    """The command already on screen for `host` while it can still enroll, else a fresh one.

    Every mount of the checklist and every tab asked for a command, and each ask used to mint
    one -- voiding the command a person had just copied into a terminal. Only the explicit
    "Get a new command" (`mint_install_token`) replaces a live one now.
    """
    from .crypto import decrypt

    if host.this_computer:
        raise NotAServer(NOT_A_SERVER)
    live = (
        BoxInstallToken.objects.filter(
            host=host,
            used_at__isnull=True,
            replaced_at__isnull=True,
            expires_at__gt=timezone.now() + timedelta(minutes=10),
            sealed__isnull=False,
        )
        .order_by('-created_at')
        .first()
    )
    if live is None:
        return mint_install_token(host, user)
    return live, decrypt(live.sealed)


def rotate(host: WorkerHost) -> str:
    """Give `host` a new long-lived token and return it -- the ONLY time it exists in clear.
    A box that already had one keeps the old hash as `previous_token_hash` (see `rotated_at`)."""
    plaintext = _new_token('vbh')
    now = timezone.now()
    fields = {'token_hash': hash_token(plaintext), 'token_prefix': plaintext[:PREFIX_LEN]}
    if host.token_hash:
        fields.update(previous_token_hash=host.token_hash, rotated_at=now)
    WorkerHost.objects.filter(pk=host.pk).update(updated_at=now, **fields)
    host.refresh_from_db()
    return plaintext


def install_command(install_token: str) -> str:
    return f'curl -fsSL {settings.PUBLIC_APP_URL}/box/install.sh | sudo sh -s -- --token {install_token}'


def uninstall_command() -> str:
    """What an admin runs on a server whose box was removed: no token, the box is already gone."""
    return f'curl -fsSL {settings.PUBLIC_APP_URL}/box/uninstall.sh | sudo sh'


def install_script() -> str:
    return _INSTALL_SH.read_text().replace('__VARIC_URL__', settings.PUBLIC_APP_URL)


def ctl_script(verb: str) -> str:
    """The script behind /box/<verb>.sh: fetch this deployment's bundle, run `varic-box <verb>`."""
    if verb not in CTL_VERBS:
        raise ValueError(f'not a box command: {verb}')
    return (
        _CTL_SH.read_text()
        .replace('__VARIC_URL__', settings.PUBLIC_APP_URL)
        .replace('__VERB__', verb)
    )


def _issuer_admin(row: BoxInstallToken) -> bool:
    return WorkspaceMembership.objects.filter(
        workspace_id=row.workspace_id,
        user_id=row.created_by_id,
        status=WorkspaceMembership.Status.ACTIVE,
        role__in=ADMIN_ROLES,
    ).exists()


def enroll(install_token: str, *, hostname: str = '', os_name: str = '') -> tuple[WorkerHost, str]:
    """Spend an install token: returns the box and its new long-lived token, once.

    The spend is a conditional UPDATE (`used_at IS NULL`), so two servers racing the same
    command get one box between them, never two tokens for one row.
    """
    if not install_token or not install_token.isascii():
        raise EnrollRefused(INSTALL_UNKNOWN)
    row = (
        BoxInstallToken.objects.select_related('host')
        .filter(token_hash=hash_token(install_token))
        .first()
    )
    if row is None:
        raise EnrollRefused(INSTALL_UNKNOWN)
    if row.used_at is not None:
        raise EnrollRefused(INSTALL_USED)
    if not _issuer_admin(row):
        raise EnrollRefused(INSTALL_REVOKED)
    if row.replaced_at is not None:
        raise EnrollRefused(INSTALL_REPLACED)
    now = timezone.now()
    if row.expires_at <= now:
        raise EnrollRefused(INSTALL_EXPIRED)
    with transaction.atomic():
        if not BoxInstallToken.objects.filter(
            pk=row.pk, used_at__isnull=True, replaced_at__isnull=True
        ).update(used_at=now, sealed=None):
            raise EnrollRefused(INSTALL_USED)
        host = row.host
        first_enroll = not host.token_hash
        updates = {}
        if os_name:
            updates['os'] = os_name[:60]
        if first_enroll and hostname:
            # The server's own name is what a person recognises in the picker ("web-03"),
            # so a box takes it on first enroll; a re-enroll keeps whatever it is called.
            updates['name'] = _unique_name(host.workspace_id, hostname[:100], exclude_id=host.pk)
        if updates:
            WorkerHost.objects.filter(pk=host.pk).update(**updates)
            host.refresh_from_db()
        plaintext = rotate(host)
        # The first box to connect is the default of a workspace that has none.
        Workspace.objects.filter(pk=host.workspace_id, default_box__isnull=True).update(
            default_box=host
        )
    return host, plaintext


class BoxInUse(Exception):
    """A box that still serves projects: they move first, so none is left without code."""

    def __init__(self, projects):
        self.projects = projects
        # With the id: two projects on one box can share a name, and "project-todo" alone
        # did not say which to move (real box, 2026-09-27).
        names = ', '.join(f'{p["name"]} (#{p["id"]})' for p in projects)
        super().__init__(f'Move these projects to another worker first: {names}.')


_NEVER = datetime(1970, 1, 1, tzinfo=UTC)


def remove_box(workspace, host: WorkerHost) -> None:
    """Take a box out of its workspace -- the way out for one that is never coming back.

    Refused while a project still lives on it. Every unit pinned to it ends now, by name,
    instead of waiting forever for a box nobody will reconnect; one it was running ends as a
    lost box would. The default moves to the freshest remaining box. Deleting the row is what
    revokes the box's token: a server still holding it gets 401s from here on.
    """
    from . import host_work, host_work_kinds
    from .readiness import seen_at

    with transaction.atomic():
        host_work.lock_workspace_claims(workspace.id)
        projects = list(
            Project.objects.filter(box=host, deleted_at__isnull=True)
            .order_by('name')
            .values('id', 'name')
        )
        if projects:
            raise BoxInUse(projects)
        active = HostWork.objects.filter(
            Q(pinned_to=host) | Q(host=host),
            state__in=[HostWork.State.QUEUED, HostWork.State.RUNNING],
        ).select_related('project')
        for work in active:
            if work.kind in host_work.HOUSEKEEPING:
                reason = host_work.box_gone(work.kind, host.name)
                host_work.finish(
                    work, state=HostWork.State.FAILED, reason=reason, error_kind='box_removed'
                )
            else:
                host_work_kinds.handler(work.kind).on_lost(work)
        type(workspace).objects.select_for_update().filter(pk=workspace.pk).first()
        workspace.refresh_from_db(fields=['default_box'])
        if workspace.default_box_id == host.id:
            rest = _servers(workspace).filter(enabled=True).exclude(pk=host.pk)
            workspace.default_box = max(rest, key=lambda h: seen_at(h) or _NEVER, default=None)
            workspace.save(update_fields=['default_box'])
        host.delete()
    repoint_default(workspace)


def seat_lost(membership: WorkspaceMembership) -> int:
    """`membership` is going, suspended or demoted: an install command that seat copied
    enrolls nothing (`enroll` checks the issuer too). Returns the commands ended."""
    if membership.status != WorkspaceMembership.Status.ACTIVE:
        return 0
    return BoxInstallToken.objects.filter(
        workspace_id=membership.workspace_id,
        created_by_id=membership.user_id,
        used_at__isnull=True,
        replaced_at__isnull=True,
    ).update(replaced_at=timezone.now(), sealed=None)
