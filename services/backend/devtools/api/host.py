"""The worker-box surface: a box says what it measured, and asks what it may serve.

A SECOND CLIENT CLASS, and the namespace says so. `/host/*` is not `/runner/*` because a
box is not a runner process: mixing them invites the next person to hand a box a
`RunnerToken` "since it's already there", and that token is one project's secret by
construction. `docs/CONTRACT.md` §"The worker-box surface" is the freeze.

`router` IS api.py's router, so these routes register on import; `api/__init__.py` imports
the split modules last, and that import order is the route-registration order.

Also here: the OPERATOR half (`/workers/*`, session auth, staff only) that mints a box's
token and lists what has checked in. Same domain, different audience — kept in one module
so the two halves of "what is a box" cannot drift apart.
"""

import secrets

from django.conf import settings
from django.http import HttpResponse
from django.utils import timezone
from ninja.errors import HttpError
from ninja.security import HttpBearer

from core import release
from credentials_core import private_reach

from .. import api, box_code, box_cutover, box_move, boxes, branch_truth, local_box
from ..models import WorkerHost, WorkerHostProject, Workspace
from ..schemas import (
    BoxChoice,
    BoxEnrollIn,
    BoxEnrollOut,
    BoxInstallOut,
    BoxRow,
    BoxUninstallOut,
    HostAssignmentRow,
    HostAssignmentsOut,
    HostObservedIn,
    HostObservedOut,
    WorkerHostCreate,
    WorkerHostMinted,
    WorkerHostRow,
)
from .members import _workspace_member_or_403

router = api.router

# The box↔control-plane protocol version, carried on every host response.
#
# DELIBERATELY NOT SPELLED `CONTRACT_VERSION`. This repo already has two counters with
# that name (the cloud runner surface at 3, the desktop shell trio at 18) and conflating
# them is worse than a stale number; the way a third becomes a fourth kind of confusion is
# by sharing the name. NEITHER existing counter moves for this surface: no runner-facing
# endpoint and no desktop shape changes.
#
# 2: a box may claim ticket and scan units as supervised runner processes (`host_demand`),
# fetch the project's runner token for one (H7), and report how the process exited. A v1
# agent never sends `protocol=2`, so it is never handed a process unit.
HOST_PROTOCOL_VERSION = 2

# How often a box should come back. Sent on every H1 so the cadence is the control
# plane's decision and not a constant compiled into an installed agent.
POLL_INTERVAL_S = 5
OBSERVED_INTERVAL_S = 60


class WorkerHostAuth(HttpBearer):
    """Box-level auth. Resolves to a HOST, never to a project.

    No `X-varic-Host` header: the token IS the box. Two DISJOINT secret spaces — a
    RunnerToken does not open this door, and this token does not open `/runner/*`.

    It lives here rather than beside the other auth classes for one measured reason:
    `api/__init__.py` is at 474 of the 500-line hard wall (`services/backend` has zero
    baseline entries, so there is no ratchet to lean on). Nothing is lost — a decorator
    reads its auth class at import time from the module it is written in.

    `enabled` is deliberately NOT a filter here: a disabled box must authenticate and be
    TOLD it is disabled (H1's response) rather than poll into a 401 it cannot explain.
    """

    def authenticate(self, request, token):
        # .isascii() FIRST: compare_digest raises TypeError on any codepoint >127, which
        # an UNAUTHENTICATED caller could send to force a 500 on every route here.
        if not token or not token.isascii():
            return None
        digest = boxes.hash_token(token)
        host = WorkerHost.objects.filter(token_hash=digest).first()
        if host is None:
            host = self.previous(request, digest)
        elif not secrets.compare_digest(digest, host.token_hash):
            return None
        if host is None:
            return None
        now = timezone.now()
        # Coarsened exactly like RunnerTokenAuth: a 5s poll must not write a row per
        # request for a field nobody reads at that resolution.
        if host.last_seen_at is None or host.last_seen_at < now - _seen_every(host):
            WorkerHost.objects.filter(pk=host.pk).update(last_seen_at=now)
            # And on the instance: H1 `save()`s it, which would write the stale value back.
            host.last_seen_at = now
        return host

    def previous(self, request, digest):
        """A token a re-enroll replaced opens nothing here."""
        return None


def _seen_every(host):
    """How often a box's stamp is rewritten: minutes for a server, and the local runner's
    ten seconds for the agent on this computer, whose liveness a setup press reads."""
    from ..local_box import RUNNER_SEEN_EVERY

    return RUNNER_SEEN_EVERY if host.this_computer else api._RUNNER_SEEN_GRANULARITY


class InFlightHostAuth(WorkerHostAuth):
    """H4/H5 only: also accepts the token a re-enroll REPLACED, flagged on the request so the
    route can hold it to units claimed before `rotated_at`. A rotation lets the running job
    report its end; it is not a second key to anything else."""

    def previous(self, request, digest):
        host = WorkerHost.objects.filter(previous_token_hash=digest).first()
        if host is None or not secrets.compare_digest(digest, host.previous_token_hash):
            return None
        request.box_token_rotated = True
        return host


def _effective_kinds(host: WorkerHost, edge: WorkerHostProject | None) -> list[str]:
    """A per-edge list overrides the host's; `[]` means inherit, never "none"."""
    if edge is not None and edge.work_kinds:
        return list(edge.work_kinds)
    return list(host.work_kinds or [])


def _public(raw) -> str | None:
    """`raw` when it is a public IP, else None: a private address is no answer to "what does a
    tool's firewall see" (R797)."""
    try:
        return private_reach.public_ip(raw) or None
    except private_reach.BadEntry:
        return None


def _healthy(host: WorkerHost, payload: HostObservedIn) -> bool:
    """A check-in that may move its workspace off the fleet: a probe that ran and passed, from an
    agent that can run tickets, on an enabled box that belongs to a workspace."""
    return bool(
        settings.VARIC_BOX_EXECUTION
        # "This computer" checks in too, and is not a server: it never moves a workspace.
        and not host.this_computer
        and host.enabled
        and host.workspace_id is not None
        and payload.host_protocol >= 2
        and payload.isolation.get('ok') is True
    )


# ── H1/H2: the box ────────────────────────────────────────────────────────────


@router.post('/host/observed/', response=HostObservedOut, auth=WorkerHostAuth())
def host_observed(request, payload: HostObservedIn):
    """The box reports what it MEASURED, and is told what it may do.

    Ownership contract: this writes observed columns and
    NOTHING else. `HostObservedIn` cannot even express name/enabled/work_kinds/
    max_concurrent, which is a stronger guarantee than a handler remembering not to
    read them — a box that renames or re-scopes itself is a box that has granted itself
    work, and no amount of "we trust our own machines" makes that a shape worth having.
    """
    host: WorkerHost = request.auth
    now = timezone.now()
    # What a box measured is free text of whatever length its tools print (`docker --version`
    # from a distro package is 52 characters). Cut to the column: an over-long one was a 500
    # on every report, so the box never recorded a probe and never took its workspace's work.
    for name in ('agent_version', 'runner_version', 'container_runtime', 'runtime_version'):
        width = WorkerHost._meta.get_field(name).max_length
        setattr(host, name, getattr(payload, name)[:width])
    host.disk_free_gb = payload.disk_free_gb
    host.workspace_root = payload.workspace_root[
        : WorkerHost._meta.get_field('workspace_root').max_length
    ]
    host.last_error = payload.last_error
    host.observed_at = now
    # R797: where the box connects out from, as nginx saw it, and what its own host.env says.
    host.observed_ip = _public(request.META.get('HTTP_X_REAL_IP'))
    host.configured_public_ip = _public(payload.public_ip)
    if payload.allow_digest is not None:
        host.allow_digest = payload.allow_digest[
            : WorkerHost._meta.get_field('allow_digest').max_length
        ]
    if payload.isolation:
        # Only stamp isolation_at when a probe actually ran — a heartbeat with no probe
        # must not make a stale measurement look fresh.
        host.isolation = payload.isolation
        host.isolation_at = now
    host.save()
    if _healthy(host, payload):
        box_cutover.cutover(host.workspace_id)
    return HostObservedOut(
        name=host.name,
        enabled=host.enabled,
        work_kinds=list(host.work_kinds or []),
        max_concurrent=host.max_concurrent,
        poll_interval_s=POLL_INTERVAL_S,
        observed_interval_s=OBSERVED_INTERVAL_S,
        host_protocol=HOST_PROTOCOL_VERSION,
    )


@router.get('/host/assignments/', response=HostAssignmentsOut, auth=WorkerHostAuth())
def host_assignments(request, response: HttpResponse):
    """Which projects this box may serve: the ones assigned to it, minus explicit exclusions.

    NO SECRET RIDES THIS RESPONSE. The per-project `RunnerToken` a ticket unit needs is
    fetched out of band, per unit, from `/runner/credentials/` — minting one here for
    every project in the deployment would put a write and a new secret on a 60s poll for
    boxes that do no ticket work at all.
    """
    host: WorkerHost = request.auth
    response['Cache-Control'] = 'no-store'
    edges = {e.project_id: e for e in WorkerHostProject.objects.filter(host=host)}
    projects = host.authorised_projects().order_by('id')
    return HostAssignmentsOut(
        host=host.name,
        enabled=host.enabled,
        work_kinds=list(host.work_kinds or []),
        projects=[
            HostAssignmentRow(
                project_id=p.id,
                name=p.name,
                github_repo=p.github_repo or '',
                default_branch=branch_truth.known(p),
                work_kinds=_effective_kinds(host, edges.get(p.id)),
            )
            for p in projects
        ],
    )


# ── The operator's half ───────────────────────────────────────────────────────


def _staff_or_403(request):
    """Deployment scope, so the gate is the deployment's own staff flag.

    varic.ai is multi-tenant: a fleet listing is not a per-project resource and must not
    become an enumeration of everyone's machines. A self-hoster's first superuser is
    staff, so the single-tenant case is unaffected.
    """
    if not request.user.is_staff:
        raise HttpError(403, 'Staff only.')


def _worker_row(host: WorkerHost) -> WorkerHostRow:
    return WorkerHostRow(
        id=host.id,
        name=host.name,
        enabled=host.enabled,
        work_kinds=list(host.work_kinds or []),
        max_concurrent=host.max_concurrent,
        last_seen_at=host.last_seen_at.isoformat() if host.last_seen_at else None,
        observed_at=host.observed_at.isoformat() if host.observed_at else None,
        agent_version=host.agent_version,
        container_runtime=host.container_runtime,
        runtime_version=host.runtime_version,
        disk_free_gb=host.disk_free_gb,
        workspace_root=host.workspace_root,
        isolation=host.isolation or {},
        last_error=host.last_error,
    )


@router.get('/workers/', response=list[WorkerHostRow])
def list_workers(request):
    """Every box in this deployment. The token is NOT on this response, ever."""
    _staff_or_403(request)
    return [_worker_row(h) for h in WorkerHost.objects.filter(this_computer=False)]


@router.post('/workers/', response=WorkerHostMinted)
def mint_worker(request, payload: WorkerHostCreate):
    """Register a box and hand back its token ONCE — the only response that carries it.

    The name is the operator's, and it is unique within its workspace: two boxes called
    `worker` is how a fleet becomes unreadable at exactly the moment somebody is trying to work out which
    machine went quiet.
    """
    _staff_or_403(request)
    name = (payload.name or '').strip()
    if not name:
        raise HttpError(400, 'A worker needs a name.')
    workspace_id = payload.workspace_id
    if workspace_id is not None and not Workspace.objects.filter(pk=workspace_id).exists():
        raise HttpError(404, 'No such workspace.')
    if WorkerHost.objects.filter(workspace_id=workspace_id, name=name).exists():
        raise HttpError(409, f'A worker called {name!r} already exists.')
    host = WorkerHost.objects.create(
        workspace_id=workspace_id, name=name, work_kinds=list(payload.work_kinds or [])
    )
    return WorkerHostMinted(id=host.id, name=host.name, token=boxes.rotate(host))


# ── A workspace's boxes ───────────────────────────────────────────────────────
# Any active member lists the boxes and chooses the default among connected ones; only an admin
# adds, re-issues, uninstalls or removes one (R538): an enrolled machine is handed the team's
# GitHub token with its work. The box's own token never appears on any of these -- an admin only
# ever holds a single-use install command.


def _box_row(host: WorkerHost, default_id) -> BoxRow:
    from ..readiness import seen_at  # the same freshest-stamp rule the checklist uses

    seen = seen_at(host)
    server = release.version_or_empty()
    if host.this_computer:
        state = 'match'  # the desktop app is its server and its box, one build
    elif host.observed_at is None:
        state = 'unknown'
    else:
        state = release.skew(host.agent_version, server)
    return BoxRow(
        id=host.id,
        name=host.name,
        os=host.os,
        online=box_code.online(host),
        last_seen_at=seen.isoformat() if seen else None,
        is_default=host.id == default_id,
        enrolled=bool(host.token_hash),
        token_prefix=host.token_prefix,
        this_computer=host.this_computer,
        agent_version=host.agent_version,
        server_version=server,
        version_state=state,
    )


def _box_or_404(workspace_id: int, box_id: int) -> WorkerHost:
    host = WorkerHost.objects.filter(pk=box_id, workspace_id=workspace_id).first()
    if host is None:
        raise HttpError(404, 'Worker not found')
    return host


def _install_out(request, host: WorkerHost, fresh: bool = True) -> BoxInstallOut:
    mint = boxes.mint_install_token if fresh else boxes.current_install_token
    row, plaintext = mint(host, request.user)
    return BoxInstallOut(
        box=_box_row(host, Workspace.objects.get(pk=host.workspace_id).default_box_id),
        install_command=boxes.install_command(plaintext),
        expires_at=row.expires_at.isoformat(),
    )


def _member_workspace(request, workspace_id: int) -> Workspace:
    return _workspace_member_or_403(request, workspace_id).workspace


@router.get('/workspaces/{workspace_id}/boxes/', response=list[BoxRow])
def list_boxes(request, workspace_id: int):
    """The servers, and -- in the desktop app -- "This computer" first, where its local
    projects and its agents with no box of their own run."""
    workspace = _member_workspace(request, workspace_id)
    here = [local_box.this_computer(workspace.id)] if local_box.on_this_computer() else []
    return [_box_row(h, workspace.default_box_id) for h in [*here, *boxes.servers(workspace)]]


@router.post('/workspaces/{workspace_id}/boxes/', response=BoxInstallOut)
def add_box(request, workspace_id: int):
    """A new box and the one command that connects a server to it. Not on the desktop app: its
    workspace runs on "This computer", and an install command there names this machine's own
    address, which no server reaches. Servers join cloud workspaces."""
    workspace = api._workspace_admin_or_403(request, workspace_id)
    if local_box.on_this_computer():
        raise HttpError(409, boxes.LOCAL_ADDS_NO_SERVER)
    return _install_out(request, boxes.create_box(workspace))


@router.get('/workspaces/{workspace_id}/boxes/uninstall-command/', response=BoxUninstallOut)
def box_uninstall_command(request, workspace_id: int):
    """What to run on a removed box's server to take the agent off it. The address is this
    deployment's public one: the app cannot know it (the desktop app's origin is its own).
    Declared above `boxes/{box_id}/`, whose untyped segment would take this path as an id."""
    api._workspace_admin_or_403(request, workspace_id)
    return BoxUninstallOut(uninstall_command=boxes.uninstall_command())


@router.post('/workspaces/{workspace_id}/boxes/{box_id}/install-command/', response=BoxInstallOut)
def box_install_command(request, workspace_id: int, box_id: int, fresh: bool = False):
    """The box's install command: the live one when there is one, so every tab and mount shows
    the command a person may already have copied. `fresh` is "Get a new command": it replaces
    any unused one. Running it on a server re-enrolls the box, which is also how a leaked box
    token is rotated."""
    api._workspace_admin_or_403(request, workspace_id)
    try:
        return _install_out(request, _box_or_404(workspace_id, box_id), fresh=fresh)
    except boxes.NotAServer as refusal:
        raise HttpError(409, str(refusal)) from None


@router.delete(
    '/workspaces/{workspace_id}/boxes/{box_id}/', response={200: list[BoxRow], 409: dict}
)
def remove_box(request, workspace_id: int, box_id: int):
    """ "Remove this box": a dead one's pinned work ends by name and the default moves to a
    live box. 409 with `projects` while any project still lives on it -- move them first.
    Answers with the boxes that remain."""
    workspace = api._workspace_admin_or_403(request, workspace_id)
    host = _box_or_404(workspace_id, box_id)
    if host.this_computer:
        raise HttpError(409, boxes.NOT_A_SERVER)
    try:
        boxes.remove_box(workspace, host)
    except boxes.BoxInUse as refusal:
        return 409, {'detail': str(refusal), 'projects': refusal.projects}
    workspace.refresh_from_db(fields=['default_box'])
    return 200, [_box_row(h, workspace.default_box_id) for h in boxes.servers(workspace)]


@router.put('/workspaces/{workspace_id}/default-box/', response=BoxRow)
def set_default_box(request, workspace_id: int, payload: BoxChoice):
    workspace = _member_workspace(request, workspace_id)
    host = _box_or_404(workspace_id, payload.box_id)
    if host.this_computer:
        raise HttpError(409, boxes.NOT_A_SERVER)
    if not host.token_hash:
        raise HttpError(409, boxes.NEVER_CONNECTED)
    workspace.default_box = host
    workspace.save(update_fields=['default_box'])
    return _box_row(host, host.id)


@router.patch('/projects/{project_id}/box/', response=BoxRow)
def set_project_box(request, project_id: int, payload: BoxChoice):
    """The checklist's box picker and "Use this box": the SAME move as `move-box/` -- copy onto
    the new box, switch once it lands, clean the old one -- never an instant switch that
    leaves chat with no code. Picking the box it is already on is a no-op, not a refusal.
    Another workspace's box is a 404, never a 403: a probe must not learn it exists."""
    project = api.get_owned_project_or_404(request, project_id)
    host = _box_or_404(project.workspace_id, payload.box_id)
    if project.box_id != host.id:
        try:
            box_move.start(project, host)
        except box_move.MoveRefused as refusal:
            raise HttpError(409, str(refusal)) from None
    # "Use this box" on a server that just connected, while the default sits offline.
    boxes.repoint_default(project.workspace)
    return _box_row(host, project.workspace.default_box_id)


@router.post('/host/enroll/', response={200: BoxEnrollOut, 409: dict}, auth=None)
def host_enroll(request, payload: BoxEnrollIn):
    """The install script spends its single-use token here and gets the box's token, once."""
    try:
        host, token = boxes.enroll(
            payload.install_token, hostname=payload.hostname.strip(), os_name=payload.os.strip()
        )
    except boxes.EnrollRefused as refusal:
        return 409, {'detail': str(refusal), 'code': refusal.code}
    return 200, BoxEnrollOut(token=token, box_name=host.name, host_protocol=HOST_PROTOCOL_VERSION)


@router.get('/box/install.sh', auth=None)
def box_install_script(request):
    """The script behind the install command, with this deployment's address in it."""
    return HttpResponse(boxes.install_script(), content_type='text/x-shellscript')


@router.get('/box/{verb}.sh', auth=None)
def box_ctl_script(request, verb: str):
    """/box/status.sh, /box/restart.sh, /box/uninstall.sh: the box command, run from the bundle.

    No token: the script only acts on the machine it runs on, as root there, and it carries
    nothing but this deployment's public address."""
    if verb not in boxes.CTL_VERBS:
        raise HttpError(404, 'Not found')
    return HttpResponse(boxes.ctl_script(verb), content_type='text/x-shellscript')
