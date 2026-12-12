"""The invite link's own front door: read the invitation signed out, then join with a
password and land in the team, signed in. No detour through /login or /signup.

The token is the proof: it reached the invited address, so it may say whom it is for and
whether that address already has an account here — to its holder and nobody else. Open
sign-up already reveals the same fact ("That email is already registered").
"""

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.db import transaction
from ninja.errors import HttpError

from .. import api
from ..models import WorkspaceInvite
from ..schemas import InviteJoinRequest, InvitePublicOut, WorkspaceOut
from .core_accounts import (
    address_proved,
    admitted_by_staff,
    create_account,
    mark_proved,
    open_session,
    require_csrf,
)

router = api.router

GONE = 'That invitation is no longer valid.'


def _invite_and_account(token: str):
    """The usable invite and the account at its address (or None), else 404. Invite-only
    mode (R443) admits a NEW account only on a staff-sent invite, exactly as signup does;
    to everyone else that invite does not exist."""
    invite = (
        WorkspaceInvite.objects.select_related('workspace__created_by', 'created_by')
        .filter(token=token)
        .first()
    )
    if invite is None or not invite.is_usable():
        raise HttpError(404, GONE)
    # The same lookup EmailBackend signs in with, so "has an account" means "can sign in".
    user = get_user_model().objects.filter(email__iexact=invite.email).first()
    if user is None and settings.VARIC_SIGNUP == 'invite' and not admitted_by_staff(invite):
        raise HttpError(404, GONE)
    return invite, user


# TODO(R735): add the front-door throttle (per client address) once auth_throttle lands.
@router.get('/invitations/{token}/', response=InvitePublicOut, auth=None)
def read_invitation(request, token: str):
    invite, user = _invite_and_account(token)
    return InvitePublicOut(
        email=invite.email,
        workspace_name=invite.workspace.name,
        inviter_name=invite.created_by.username if invite.created_by else None,
        has_account=user is not None,
    )


# TODO(R735): add the front-door throttle (per client address) once auth_throttle lands.
@router.post('/invitations/{token}/join/', response=WorkspaceOut, auth=None)
def join_invitation(request, token: str, data: InviteJoinRequest):
    """No account → create one with this password and no personal workspace. Account → its
    password, checked against the invited address only. Either way the invite is redeemed
    and the browser signed in, with the team as the active workspace. The address counts as
    proved exactly when signup would count it (`address_proved`)."""
    require_csrf(request)
    invite, user = _invite_and_account(token)
    if user is not None:
        user = authenticate(request, email=invite.email, password=data.password)
        if user is None:
            raise HttpError(401, "That password doesn't match this account.")
    try:
        with transaction.atomic():
            if user is None:
                user, _ = create_account(invite.email.lower(), data.password, invite)
            elif address_proved(invite):
                mark_proved(user, invite.email.lower())
            m = invite.redeem(user)
    except WorkspaceInvite.Gone:
        raise HttpError(404, GONE)
    except WorkspaceInvite.Refused as e:
        raise HttpError(409, str(e))
    open_session(request, user, invite.workspace_id)
    m.workspace = invite.workspace
    return api._membership_out(m, invite.workspace_id)
