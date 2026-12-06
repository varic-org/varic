"""Workspace roster, join requests and invitations.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

import secrets
from datetime import timedelta

from django.db import transaction
from ninja.errors import HttpError

from .. import api, runner_tokens
from ..models import Workspace, WorkspaceInvite, WorkspaceMembership
from ..schemas import (
    InviteCreate,
    WorkspaceInviteOut,
    WorkspaceMemberOut,
    WorkspaceOut,
    WorkspaceRosterOut,
)

router = api.router


@router.post('/workspaces/{workspace_id}/request/', response=WorkspaceOut)
def request_to_join(request, workspace_id: int):
    """Ask to join. Creates a REQUESTED row, which grants nothing until an admin
    approves — the mirror of an INVITED row, which grants nothing until the invitee
    accepts. Only reachable for a workspace the caller could already see."""
    ws = Workspace.objects.filter(id=workspace_id, discoverable=True).first()
    if ws is None or ws.join_policy != Workspace.JoinPolicy.REQUEST:
        raise HttpError(404, 'No such workspace.')
    m, created = WorkspaceMembership.objects.get_or_create(
        workspace=ws,
        user=request.user,
        defaults={
            'role': WorkspaceMembership.Role.MEMBER,
            'status': WorkspaceMembership.Status.REQUESTED,
        },
    )
    if not created and m.status == WorkspaceMembership.Status.ACTIVE:
        raise HttpError(409, 'You are already a member.')
    m.workspace = ws
    return api._membership_out(m, request.session.get('active_workspace_id'))


@router.post('/workspaces/{workspace_id}/accept/', response=WorkspaceOut)
def accept_workspace_invite(request, workspace_id: int):
    """The invitee's own click. Carried over verbatim from #351 — the one rule from
    that PR worth keeping: a row somebody else created grants nothing until the
    subject acts."""
    m = (
        WorkspaceMembership.objects.filter(
            workspace_id=workspace_id,
            user=request.user,
            status=WorkspaceMembership.Status.INVITED,
        )
        .select_related('workspace')
        .first()
    )
    if m is None:
        raise HttpError(404, 'No pending invitation.')
    m.status = WorkspaceMembership.Status.ACTIVE
    m.save(update_fields=['status', 'updated_at'])
    request.session['active_workspace_id'] = m.workspace_id
    return api._membership_out(m, m.workspace_id)


@router.post('/workspaces/{workspace_id}/members/{user_id}/approve/', response=WorkspaceOut)
def approve_request(request, workspace_id: int, user_id: int):
    ws = api._workspace_admin_or_403(request, workspace_id)
    m = (
        WorkspaceMembership.objects.filter(
            workspace=ws,
            user_id=user_id,
            status=WorkspaceMembership.Status.REQUESTED,
        )
        .select_related('workspace')
        .first()
    )
    if m is None:
        raise HttpError(404, 'No pending request.')
    m.status = WorkspaceMembership.Status.ACTIVE
    m.save(update_fields=['status', 'updated_at'])
    return api._membership_out(m)


@router.delete('/workspaces/{workspace_id}/members/{user_id}/', response={200: None, 404: None})
def remove_member(request, workspace_id: int, user_id: int):
    """Also serves 'deny a request'. Refuses to strand a workspace without an owner."""
    ws = api._workspace_admin_or_403(request, workspace_id)
    m = WorkspaceMembership.objects.filter(workspace=ws, user_id=user_id).first()
    if m is None:
        return 404, None
    if (
        m.role == WorkspaceMembership.Role.OWNER
        and WorkspaceMembership.objects.filter(
            workspace=ws,
            role=WorkspaceMembership.Role.OWNER,
            status=WorkspaceMembership.Status.ACTIVE,
        ).count()
        <= 1
    ):
        raise HttpError(409, 'Transfer ownership before removing the last owner.')
    with transaction.atomic():
        runner_tokens.seat_lost(m)  # the runners are the team's; the copies this person read die
        m.delete()
    return 200, None


# ── Workspace roster + invitations ────────────────────────────────────────────
# Everything the Teams settings pane reads or writes. Deliberately NO role column:
# role exists in the data but changes nothing a person can do (access_q filters on
# status alone), and no endpoint can change one — a role control would imply a
# permission model the backend does not have.


def _member_out(m) -> 'WorkspaceMemberOut':
    return WorkspaceMemberOut(
        user_id=m.user_id,
        username=m.user.username,
        email=m.user.email or '',
        status=m.status,
        joined_at=m.created_at.isoformat(),
    )


def _invite_link(i) -> str:
    return f'{dj_settings_for_invites().PUBLIC_APP_URL}/invite/{i.token}'


def _invite_out(i, is_admin: bool) -> 'WorkspaceInviteOut':
    from django.utils import timezone

    expired = i.expires_at <= timezone.now()
    return WorkspaceInviteOut(
        id=i.id,
        email=i.email,
        invited_by=(i.created_by.username if i.created_by_id else ''),
        created_at=i.created_at.isoformat(),
        expires_at=i.expires_at.isoformat(),
        expired=expired,
        invite_url=_invite_link(i) if is_admin and not expired else None,
    )


def _workspace_member_or_403(request, workspace_id: int):
    """Any ACTIVE member may READ the roster. Knowing who else is in a workspace you
    already belong to is not privileged — and hiding it would only push people to ask
    an admin, who can see it anyway."""
    m = (
        WorkspaceMembership.objects.filter(
            workspace_id=workspace_id,
            user=request.user,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        .select_related('workspace')
        .first()
    )
    if m is None:
        raise HttpError(403, 'You are not a member of that workspace.')
    return m


@router.get('/workspaces/{workspace_id}/members/', response=WorkspaceRosterOut)
def workspace_roster(request, workspace_id: int):
    """The Teams pane in one read.

    Members, join requests and pending invitations arrive together on purpose: they
    are three views of the same question ("who is in Acme, and who is trying to be"),
    and three round-trips would let the tab counts disagree with each other.
    """
    from .. import mailer

    me = _workspace_member_or_403(request, workspace_id)
    ws = me.workspace
    is_admin = me.role in (WorkspaceMembership.Role.OWNER, WorkspaceMembership.Role.ADMIN)
    rows = list(WorkspaceMembership.objects.filter(workspace=ws).select_related('user'))
    active_like = [
        m
        for m in rows
        if m.status in (WorkspaceMembership.Status.ACTIVE, WorkspaceMembership.Status.SUSPENDED)
    ]
    return WorkspaceRosterOut(
        id=ws.id,
        name=ws.name,
        slug=ws.slug,
        member_count=sum(1 for m in rows if m.status == WorkspaceMembership.Status.ACTIVE),
        is_admin=is_admin,
        email_enabled=mailer.is_configured(),
        members=[_member_out(m) for m in active_like],
        requests=[_member_out(m) for m in rows if m.status == WorkspaceMembership.Status.REQUESTED],
        invitations=[
            _invite_out(i, is_admin)
            for i in ws.invites.filter(accepted_at__isnull=True, revoked=False).select_related(
                'created_by'
            )
        ],
    )


INVITES_PER_DAY = 50
DAY, RESEND = timedelta(days=1), timedelta(hours=1)


@router.post('/workspaces/{workspace_id}/invitations/', response=list[WorkspaceInviteOut])
def create_invitations(request, workspace_id: int, data: InviteCreate):
    """Invite people by email. One invitation per address, good only for that address.

    Partial success is the normal case — one bad address in a paste of six must not
    lose the other five — so this returns what it created rather than failing the
    batch, and an address that is already a member is skipped rather than erroring.
    """
    from html import escape

    from django.utils import timezone

    from .. import mailer

    ws = api._workspace_admin_or_403(request, workspace_id)
    if not api._email_verified(request.user):
        raise HttpError(403, 'Verify your email address before you invite people.')
    now = timezone.now()
    sent = WorkspaceInvite.objects.filter(created_by=request.user, updated_at__gte=now - DAY)
    room = max(0, INVITES_PER_DAY - sent.count())

    seen_members = set(
        WorkspaceMembership.objects.filter(workspace=ws)
        .exclude(status=WorkspaceMembership.Status.REQUESTED)
        .values_list('user__email', flat=True)
    )
    seen_members = {e.lower() for e in seen_members if e}

    created = []
    for raw in (data.emails or [])[:room]:
        email = (raw or '').strip().lower()
        if not email or '@' not in email or email in seen_members:
            continue
        if WorkspaceInvite.objects.filter(email=email, updated_at__gte=now - RESEND).exists():
            continue  # one invitation an hour per address, from anyone
        invite, _ = WorkspaceInvite.objects.update_or_create(
            workspace=ws,
            email=email,
            accepted_at=None,
            revoked=False,
            defaults={
                'token': secrets.token_urlsafe(32),
                'created_by': request.user,
                'expires_at': timezone.now() + timedelta(days=7),
                'role': WorkspaceMembership.Role.MEMBER,
            },
        )
        link, who, name, to = (escape(v) for v in (_invite_link(invite), request.user.username,
                                                   ws.name, email))  # fmt: skip
        c = mailer.EMAIL_COLOURS
        mailer.send_email(
            email,
            ' '.join(f'{request.user.username} invited you to {ws.name} on varic'.split()),
            f'<div style="font-family:-apple-system,Segoe UI,sans-serif;font-size:15px;color:{c["text"]}">'
            f'<p><strong>{who}</strong> invited you to join '
            f'<strong>{name}</strong> on varic.</p>'
            f'<p style="margin:24px 0"><a href="{link}" style="background:{c["accent"]};color:{c["on_accent"]};'
            f'padding:10px 18px;border-radius:6px;text-decoration:none;font-weight:600">'
            f'Join {name}</a></p>'
            f'<p style="color:{c["muted"]};font-size:13px">This invitation is for {to} and '
            f'expires in 7 days.</p></div>',
        )
        created.append(invite)
    return [_invite_out(i, is_admin=True) for i in created]


def dj_settings_for_invites():
    from django.conf import settings as s

    return s


@router.delete(
    '/workspaces/{workspace_id}/invitations/{invite_id}/', response={200: None, 404: None}
)
def revoke_invitation(request, workspace_id: int, invite_id: int):
    ws = api._workspace_admin_or_403(request, workspace_id)
    invite = WorkspaceInvite.objects.filter(id=invite_id, workspace=ws).first()
    if invite is None:
        return 404, None
    invite.revoked = True
    invite.save(update_fields=['revoked', 'updated_at'])
    return 200, None


@router.post('/invitations/{token}/accept/', response=WorkspaceOut)
def accept_invitation(request, token: str):
    """Redeem an invitation. The invitee's own click — an admin cannot do this for them.

    Bound to the address it was sent to: signed in as someone else, this refuses
    rather than quietly joining the wrong account to the workspace.
    """
    from django.utils import timezone

    invite = WorkspaceInvite.objects.filter(token=token).select_related('workspace').first()
    if invite is None or not invite.is_usable():
        raise HttpError(404, 'That invitation is no longer valid.')
    if (request.user.email or '').lower() != invite.email.lower():
        raise HttpError(
            403,
            f'This invitation was sent to {invite.email}. Sign in as that account to accept it.',
        )
    with transaction.atomic():
        m, _ = WorkspaceMembership.objects.update_or_create(
            workspace=invite.workspace,
            user=request.user,
            defaults={
                'role': WorkspaceMembership.Role.MEMBER,
                'status': WorkspaceMembership.Status.ACTIVE,
                'invited_by': invite.created_by,
            },
        )
        invite.accepted_at = timezone.now()
        invite.save(update_fields=['accepted_at', 'updated_at'])
    request.session['active_workspace_id'] = invite.workspace_id
    m.workspace = invite.workspace
    return api._membership_out(m, invite.workspace_id)


@router.post('/workspaces/{workspace_id}/members/{user_id}/suspend/', response=WorkspaceOut)
def suspend_member(request, workspace_id: int, user_id: int):
    """Revoke access without losing the row. Reversible, unlike removal — which is the
    point: 'they are on leave' and 'they left the company' are different facts."""
    ws = api._workspace_admin_or_403(request, workspace_id)
    m = (
        WorkspaceMembership.objects.filter(
            workspace=ws,
            user_id=user_id,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        .select_related('workspace')
        .first()
    )
    if m is None:
        raise HttpError(404, 'No active member to suspend.')
    if (
        m.role == WorkspaceMembership.Role.OWNER
        and WorkspaceMembership.objects.filter(
            workspace=ws,
            role=WorkspaceMembership.Role.OWNER,
            status=WorkspaceMembership.Status.ACTIVE,
        ).count()
        <= 1
    ):
        raise HttpError(409, 'The last owner cannot be suspended.')
    with transaction.atomic():
        runner_tokens.seat_lost(m)
        m.status = WorkspaceMembership.Status.SUSPENDED
        m.save(update_fields=['status', 'updated_at'])
    return api._membership_out(m)


@router.post('/workspaces/{workspace_id}/members/{user_id}/restore/', response=WorkspaceOut)
def restore_member(request, workspace_id: int, user_id: int):
    ws = api._workspace_admin_or_403(request, workspace_id)
    m = (
        WorkspaceMembership.objects.filter(
            workspace=ws,
            user_id=user_id,
            status=WorkspaceMembership.Status.SUSPENDED,
        )
        .select_related('workspace')
        .first()
    )
    if m is None:
        raise HttpError(404, 'No suspended member to restore.')
    m.status = WorkspaceMembership.Status.ACTIVE
    m.save(update_fields=['status', 'updated_at'])
    return api._membership_out(m)
