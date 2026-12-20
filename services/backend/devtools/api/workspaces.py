"""Workspaces: CRUD, search, domain suggestions, runner token.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

import re
import secrets

from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from ninja.errors import HttpError

from .. import api, local_box, runner_tokens
from ..harness import scope
from ..models import (
    RunnerToken,
    Workspace,
    WorkspaceDomain,
    WorkspaceMembership,
)
from ..schemas import (
    RunnerTokenOut,
    WorkspaceCreate,
    WorkspaceOut,
    WorkspacePatch,
    WorkspaceSearchOut,
)

router = api.router


@router.get('/runner-token/', response=RunnerTokenOut)
def get_runner_token(request, project_id: int):
    project = api.get_owned_project_or_404(request, project_id)
    rt, _ = RunnerToken.objects.get_or_create(project=project)
    return RunnerTokenOut(token=rt.token)


@router.post('/runner-token/rotate/', response=RunnerTokenOut)
def rotate_runner_token(request, project_id: int):
    """A new token for the project; every copy of the old one stops (`runner_tokens`)."""
    project = api.get_owned_project_or_404(request, project_id)
    RunnerToken.objects.get_or_create(project=project)
    runner_tokens.rotate([project])
    return RunnerTokenOut(token=RunnerToken.objects.get(project=project).token)


# ── Workspaces ────────────────────────────────────────────────────────────────
# The tenancy boundary. Replaces #351's Teams, and inverts one thing: teams only
# had PUSH (an admin invites, you accept). Joining by search is PULL — you ask, an
# admin approves — so consent is now owed by whichever party did not initiate.
#
# Two rules carry the security of this whole surface:
#   1. Search returns ONLY workspaces that opted in (`discoverable`). Without that
#      opt-in, typing letters enumerates our customer list.
#   2. Domain suggestions require a VERIFIED address on a VERIFIED domain. Either
#      one missing and a stranger learns which workspaces exist at a company by
#      signing up with a guessed address.

# Addresses anyone can mint. A workspace can never claim these as its domain, or
# "join your team at gmail.com" would put strangers in each other's workspaces.
PUBLIC_EMAIL_DOMAINS = frozenset(
    {
        'gmail.com',
        'googlemail.com',
        'outlook.com',
        'hotmail.com',
        'live.com',
        'msn.com',
        'yahoo.com',
        'ymail.com',
        'icloud.com',
        'me.com',
        'mac.com',
        'proton.me',
        'protonmail.com',
        'aol.com',
        'gmx.com',
        'mail.com',
        'zoho.com',
        'yandex.com',
        'fastmail.com',
        'hey.com',
        'qq.com',
        '163.com',
        'duck.com',
    }
)


WORKSPACE_SLUG_RE = re.compile(r'^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$')
# The auto-create NAMESPACE, exactly: `ws-{user.id}` (ensure_first_workspace, below)
# and user ids are integers. The guard used to be `startswith('ws-')`, which is far wider
# than the thing it protects — "ws-team" can never collide with "ws-42" — and that width
# was the bug: a NAME like "WS Team" slugifies into the prefix, so the slugifier had to
# step back out of it, which could strip a base below this regex's 3-char floor ("WS Co"
# -> "co") or land the uniquifier back inside it ("ws" -> "ws-2"). Matching the real shape
# instead means nothing has to be stripped and those names simply create.
#
# The real shape is THREE slugs, not one: ensure_first_workspace uniquifies past a
# squat with `secrets.token_hex(2)` and `token_hex(3)`, so `ws-42-1a2b` and `ws-42-1a2b3c`
# are just as much ours as `ws-42` — and until this alternation they were mintable by a
# stranger through POST /workspaces/, protected only by hex unguessability. The suffix
# lengths are exact (4 or 6 hex) rather than `[0-9a-f]+` because _slugify_workspace's
# uniquifier appends `-2`, `-3`, … to a base: an open-ended suffix would match every one
# of those forever and spin that loop for a name like "WS 42".
_WS_NAMESPACE_RE = re.compile(r'^ws-\d+(?:-[0-9a-f]{4}|-[0-9a-f]{6})?$')


RESERVED_SLUGS = frozenset(
    {
        'admin',
        'api',
        'app',
        'auth',
        'billing',
        'blog',
        'dashboard',
        'desktop',
        'docs',
        'help',
        'join',
        'login',
        'logout',
        'new',
        'settings',
        'signup',
        'static',
        'status',
        'support',
        'varic',
        'www',
    }
)


SEARCH_MIN_CHARS = 3


def email_domain(email: str) -> str:
    return (email or '').rsplit('@', 1)[-1].strip().lower() if '@' in (email or '') else ''


def is_public_domain(domain: str) -> bool:
    return not domain or domain in PUBLIC_EMAIL_DOMAINS


def _slug_base(name: str) -> str:
    """The address `name` asks for, or '' when it holds no letter or digit an address can.
    Padded to the 3-character floor; not checked for reserved or taken."""
    base = re.sub(r'[^a-z0-9]+', '-', (name or '').lower()).strip('-')[:32].rstrip('-')
    return f'{base}-workspace' if 0 < len(base) < 3 else base


def _slugify_workspace(name: str) -> str:
    # A slug this function GENERATED must never be refused downstream — the user typed a
    # name, not a slug, so a 400 about slug rules names something they never chose.
    base = _slug_base(name) or 'workspace'
    slug, n = base, 2
    while (
        _WS_NAMESPACE_RE.match(slug)
        or Workspace.objects.filter(slug=slug).exists()
        or slug in RESERVED_SLUGS
    ):
        slug = f'{base}-{n}'[:40]
        n += 1
    return slug


def _bucket(n: int) -> str:
    if n <= 1:
        return '1 member'
    if n < 10:
        return f'{n} members'
    if n < 20:
        return '10+ members'
    return '20+ members'


@router.get('/workspaces/', response=list[WorkspaceOut])
def list_workspaces(request):
    """Every workspace the caller touches — active, invited, or requested. Invited
    and requested rows are returned so the UI can surface them, and they grant
    nothing: access_q filters on ACTIVE. With no workspace active in the session, the one a
    write would land in (`_implicit_membership`) is marked active, so every client reads one
    rule from `is_active` rather than guessing its own."""
    active_id = request.session.get('active_workspace_id')
    active = Q(workspace__memberships__status=WorkspaceMembership.Status.ACTIVE)
    qs = (
        WorkspaceMembership.objects.filter(user=request.user)
        .select_related('workspace__harness')
        .annotate(active_members=Count('workspace__memberships', filter=active))
    )
    rows = list(qs)
    if not any(
        m.workspace_id == active_id and m.status == WorkspaceMembership.Status.ACTIVE for m in rows
    ):
        implicit = api._implicit_membership(request.user)
        active_id = implicit.workspace_id if implicit else None
    return [api._membership_out(m, active_id) for m in rows]


def create_workspace_with_owner(
    user,
    name: str,
    slug: str,
    *,
    discoverable: bool = False,
    join_policy: str = Workspace.JoinPolicy.INVITE_ONLY,
    claim_domain: bool = False,
):
    """Create a workspace with `user` as its ACTIVE OWNER; returns (ws, membership).

    The one creation path for both the explicit POST /workspaces/ and the
    twins-always auto-create in create_project. Raises IntegrityError on a slug
    collision — the CALLER decides what that means (409 for an explicit create,
    retry-fetch for the auto-create, which must never 409 out of POST /projects/).
    `claim_domain=False` is the auto-create default: a surprise first workspace
    must never squat the company domain.
    """
    with transaction.atomic():
        ws = Workspace.objects.create(
            name=name,
            slug=slug,
            created_by=user,
            discoverable=discoverable,
            join_policy=join_policy,
        )
        m = WorkspaceMembership.objects.create(
            workspace=ws,
            user=user,
            role=WorkspaceMembership.Role.OWNER,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        if claim_domain:
            domain = email_domain(user.email)
            if domain and not is_public_domain(domain):
                # Claimed, NOT verified. Nothing is surfaced to strangers until an
                # admin proves the domain.
                WorkspaceDomain.objects.get_or_create(
                    workspace=ws,
                    domain=domain,
                    defaults={'verification_token': secrets.token_hex(16)},
                )
        if local_box.on_this_computer():
            _add_general(user, ws)
    return ws, m


def _add_general(user, ws):
    """The ready-to-chat agent every personal workspace starts with; deleting it is respected."""
    from .. import agents
    from ..models import Agent

    agents.create(user, ws, template=Agent.GENERAL, data={'name': 'General', 'instructions':
                  'You are a helpful assistant. Answer questions, and read files when that helps.'})  # fmt: skip


def ensure_first_workspace(user, *, name: str | None = None, slug_from_name: bool = False):
    """The workspace every account owns from its first request. Idempotent.

    `name` names it only when this call creates it (the self-host installer's first
    workspace, bootstrap_admin); an existing one is never renamed.

    Signup mints one (unless an invitation was redeemed — the invitee's home is the
    workspace they joined), the desktop's one user gets "My workspace", and a project
    create with no workspace falls back to it, so nobody is ever asked to create-or-join
    before they can do anything.

    Slug `ws-{user.id}`: always satisfies WORKSPACE_SLUG_RE, which an email
    local-part often does not. `slug_from_name` tries the name's own address first; taken,
    reserved or empty falls back. Name from the local-part (migration-0079 precedent).
    Invite-only, undiscoverable and NO domain claim — a workspace the user never
    asked for must never squat the company domain.

    A slug collision has TWO faces (L1): we raced OURSELVES (the concurrent create
    won — retry-fetch its membership), or the slug was SQUATTED by a stranger before
    the explicit route refused the ws- prefix (we hold no membership — uniquify and
    try again). Neither may ever 409 out of POST /projects/.
    """
    base = f'ws-{user.id}'
    mine = WorkspaceMembership.objects.filter(
        user=user, status=WorkspaceMembership.Status.ACTIVE
    ).select_related('workspace')
    # "Is this one ours" must be the SAME predicate the explicit route reserves with,
    # or the two disagree about what the namespace is. A bare startswith(f'{base}-')
    # accepts `ws-42-team` — a slug _WS_NAMESPACE_RE does NOT reserve, so a stranger
    # can mint it through POST /workspaces/. Make user 42 an ACTIVE member of it and
    # this function would hand back the stranger's workspace as their first one.
    # The DB does the cheap prefix narrowing; the regex decides.
    candidates = mine.filter(Q(workspace__slug=base) | Q(workspace__slug__startswith=f'{base}-'))
    m = next(
        (
            c
            for c in candidates
            if _WS_NAMESPACE_RE.match(c.workspace.slug)
            and (c.workspace.slug == base or c.workspace.slug.startswith(f'{base}-'))
        ),
        None,
    )
    # A first workspace addressed by its name is known by who made it and owns it.
    m = m or (
        mine.filter(role=WorkspaceMembership.Role.OWNER, workspace__created_by=user)
        .order_by('created_at', 'workspace_id')
        .first()
    )
    if m is not None:
        return m.workspace
    slugs = [base, f'{base}-{secrets.token_hex(2)}', f'{base}-{secrets.token_hex(3)}']
    named = _slug_base(name) if slug_from_name else ''
    if named and named not in RESERVED_SLUGS and not _WS_NAMESPACE_RE.match(named):
        slugs.insert(0, named)
    local_part = (user.email or '').split('@')[0].strip() or user.username
    for slug in slugs:
        try:
            ws, _ = create_workspace_with_owner(
                user, name or f"{local_part}'s workspace", slug, claim_domain=False
            )
            return ws
        except IntegrityError:
            m = mine.first()
            if m is not None:
                return m.workspace  # our own race's winner — adopt it
            # Someone else's slug — the next one.
    raise HttpError(403, 'You are not in a workspace yet.')


@router.post('/workspaces/', response=WorkspaceOut)
def create_workspace(request, data: WorkspaceCreate):
    name = (data.name or '').strip()
    if not name:
        raise HttpError(400, 'A workspace needs a name.')
    slug = (data.slug or '').strip().lower() or _slugify_workspace(name)
    if not WORKSPACE_SLUG_RE.match(slug):
        raise HttpError(400, 'Use 3-40 characters: lowercase letters, numbers and hyphens.')
    if slug in RESERVED_SLUGS:
        raise HttpError(400, f'"{slug}" is reserved. Try another.')
    if _WS_NAMESPACE_RE.match(slug):
        # The auto-create NAMESPACE (ws-{user.id}, twins-always D3). Exact-match
        # RESERVED_SLUGS cannot guard a family, and a squatted slug used to silently
        # block that user's first workspace forever. Scoped to `ws-<digits>` — the
        # shape the auto-create actually mints — so an ordinary name like "WS Team"
        # is not collateral.
        raise HttpError(
            400, 'Slugs like "ws-42" are reserved for workspaces Varic makes. Try another.'
        )
    domain = email_domain(request.user.email)
    # Discoverability on a public domain would let anyone with a gmail address find
    # and request to join. Refuse at creation rather than silently dropping it.
    discoverable = bool(data.discoverable) and not is_public_domain(domain)
    try:
        ws, m = create_workspace_with_owner(
            request.user,
            name,
            slug,
            discoverable=discoverable,
            join_policy=(
                Workspace.JoinPolicy.REQUEST if discoverable else Workspace.JoinPolicy.INVITE_ONLY
            ),
            claim_domain=True,
        )
    except IntegrityError:
        raise HttpError(409, f'"{slug}" is taken. Try another.')
    api.open_workspace(request, ws.id)
    m.workspace = ws
    return api._membership_out(m, ws.id)


@router.post('/workspaces/{workspace_id}/activate/', response=WorkspaceOut)
def activate_workspace(request, workspace_id: int):
    """Exactly one workspace is active at a time; this is what switches it. Server
    state rather than a client preference so the desktop and web agree, and so a
    stale client cannot read another workspace's projects by asking nicely."""
    m = (
        WorkspaceMembership.objects.filter(
            user=request.user,
            workspace_id=workspace_id,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        .select_related('workspace')
        .first()
    )
    if m is None:
        raise HttpError(403, 'You are not a member of that workspace.')
    api.open_workspace(request, workspace_id)
    return api._membership_out(m, workspace_id)


@router.get('/workspaces/search/', response=list[WorkspaceSearchOut])
def search_workspaces(request, q: str = ''):
    """Typed search. Never a directory.

    Three guards, each removable only at a cost: a minimum length (so 'a' does not
    enumerate), `discoverable=True` (so only workspaces that opted in are visible
    at all), and a hard cap on results.
    """
    q = (q or '').strip().lower()
    if len(q) < SEARCH_MIN_CHARS:
        return []
    qs = Workspace.objects.filter(discoverable=True).filter(
        Q(name__icontains=q) | Q(slug__startswith=q)
    )[:8]
    return [
        WorkspaceSearchOut(
            id=w.id,
            name=w.name,
            slug=w.slug,
            join_policy=w.join_policy,
            member_bucket=_bucket(
                w.memberships.filter(status=WorkspaceMembership.Status.ACTIVE).count()
            ),
        )
        for w in qs
    ]


@router.get('/workspaces/suggestions/', response=list[WorkspaceSearchOut])
def workspace_suggestions(request):
    """ "Your team is already on varic."

    Requires BOTH a verified address and a verified domain. Either missing and this
    tells a stranger which workspaces exist at a company — which is why it returns
    an empty list rather than an error when unverified: there is nothing to explain
    to someone who should not be told anything.
    """
    verification = getattr(request.user, 'email_verification', None)
    if verification is None or not verification.is_verified:
        return []
    domain = email_domain(request.user.email)
    if is_public_domain(domain):
        return []
    already = set(
        WorkspaceMembership.objects.filter(user=request.user).values_list('workspace_id', flat=True)
    )
    qs = (
        Workspace.objects.filter(domains__domain=domain, domains__verified=True, discoverable=True)
        .exclude(id__in=already)
        .distinct()[:5]
    )
    return [
        WorkspaceSearchOut(
            id=w.id,
            name=w.name,
            slug=w.slug,
            join_policy=w.join_policy,
            member_bucket=_bucket(
                w.memberships.filter(status=WorkspaceMembership.Status.ACTIVE).count()
            ),
        )
        for w in qs
    ]


@router.patch('/workspaces/{workspace_id}/', response=WorkspaceOut)
def patch_workspace(request, workspace_id: int, data: WorkspacePatch):
    """Rename, change discoverability (admins), or set the default harness (any member: it is
    the AI every member's work runs with, like the workspace's keys). The slug is deliberately
    NOT editable: it is in every invitation URL already sent, and changing it would silently
    break them."""
    if data.name is not None or data.discoverable is not None:
        ws = api._workspace_admin_or_403(request, workspace_id)
    else:
        from .members import _workspace_member_or_403  # its own place in the route order

        ws = _workspace_member_or_403(request, workspace_id).workspace
    if data.name is not None:
        name = data.name.strip()
        if not name:
            raise HttpError(400, 'A workspace needs a name.')
        ws.name = name
    if data.discoverable is not None:
        domain = email_domain(request.user.email)
        if data.discoverable and is_public_domain(domain):
            raise HttpError(400, 'Discoverability needs a work email domain.')
        ws.discoverable = bool(data.discoverable)
        ws.join_policy = (
            Workspace.JoinPolicy.REQUEST if ws.discoverable else Workspace.JoinPolicy.INVITE_ONLY
        )
    if data.harness_id is not None:
        # A built-in or one of this workspace's TEAM harnesses, both of which every member
        # sees; on the Varic server never a private one, whoever asks (`harness/scope.py`).
        # '' clears it.
        ws.harness = (
            scope.team_default(ws, data.harness_id, request.user) if data.harness_id else None
        )
    ws.save()
    m = WorkspaceMembership.objects.filter(workspace=ws, user=request.user).first()
    m.workspace = ws
    return api._membership_out(m, request.session.get('active_workspace_id'))
