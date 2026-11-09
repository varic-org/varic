"""Minting and revoking the extension's browser-held token (memo §2.1, plan OQ-3).

The login-tab exchange: the extension opens a Varic tab, the human signs in normally,
and that SESSION is exchanged here for a bearer token the extension stores. Session auth
is the router default, so these routes need no `auth=` — and that is the point: the only
way to get an extension token is to already be signed in as the human it will act as.

RunnerToken has no minting endpoint (it is created lazily, server-side, when a runner or box
first needs it). That model does not transfer: nothing on our side knows when a designer
installs a browser extension, so the mint has to be a route the human's own session
drives.
"""

import logging

from django.http import HttpResponse
from django.utils import timezone
from ninja.errors import HttpError

from .. import api
from ..extension.auth import ExtensionTokenAuth, resolve_origin
from ..models import ExtensionToken
from ..models.extension.extension_token import MAX_ACTIVE_PER_USER
from ..schemas import (
    ExtensionSiteOut,
    ExtensionTokenMintRequest,
    ExtensionTokenOut,
    ExtensionTokenRow,
)

router = api.router

logger = logging.getLogger('varic.devtools')


def _live(user):
    """Delegated to the model so the listing, the revoke and the auth path cannot disagree —
    this used to re-spell the predicate and would have missed IDLE_TTL entirely."""
    return ExtensionToken.objects.filter(ExtensionToken.live_q(), user=user)


@router.post('/extension/token/', response={201: ExtensionTokenOut})
def mint_extension_token(request, payload: ExtensionTokenMintRequest, response: HttpResponse):
    """Mint a token for the signed-in user. The plaintext is in this response and
    NOWHERE else — the server keeps only a SHA-256 of it.

    `Cache-Control: no-store` and never logged, following runner_credentials in
    api_runner_host.py: a secret that a proxy or a browser may cache is a secret with an
    unbounded number of copies.
    """
    # NO CAP (MAX_ACTIVE_PER_USER is None). Signing in again always works. The guard is kept
    # as a conditional rather than deleted so that restoring a bound is one number, not an
    # archaeology exercise — see the model for what it protected and why it was removed.
    if MAX_ACTIVE_PER_USER is not None and _live(request.user).count() >= MAX_ACTIVE_PER_USER:
        raise HttpError(
            409,
            f'You already have {MAX_ACTIVE_PER_USER} active extension tokens. '
            'Revoke one you no longer use, then try again.',
        )
    row, plaintext = ExtensionToken.mint(request.user, payload.label)
    response['Cache-Control'] = 'no-store'
    return 201, ExtensionTokenOut(
        token=plaintext,
        token_prefix=row.token_prefix,
        label=row.label,
        expires_at=row.expires_at.isoformat(),
        # Signup writes username=email, so these agree for everyone who signed themselves
        # up; the fallback is for accounts made by hand in admin, which can carry no address
        # at all. Never `get_full_name()` — the designer is checking WHICH LOGIN is about to
        # open a pull request, and a display name is not the thing they can check.
        account=request.user.email or request.user.username,
    )


@router.get('/extension/tokens/', response=list[ExtensionTokenRow])
def list_extension_tokens(request):
    """Live tokens for the signed-in user. Prefixes only — the plaintext is gone."""
    return [
        ExtensionTokenRow(
            id=row.id,
            token_prefix=row.token_prefix,
            label=row.label,
            created_at=row.created_at.isoformat(),
            last_used_at=row.last_used_at.isoformat() if row.last_used_at else None,
            expires_at=row.expires_at.isoformat(),
        )
        for row in _live(request.user).order_by('-created_at')
    ]


@router.delete('/extension/tokens/{token_id}/', response={204: None})
def revoke_extension_token(request, token_id: int):
    """The kill switch for a stolen laptop. The ROW SURVIVES — revocation is a stamp,
    not a delete, so the audit trail of what that credential did survives with it."""
    updated = _live(request.user).filter(id=token_id).update(revoked_at=timezone.now())
    if not updated:
        raise HttpError(404, 'Token not found')
    return 204, None


@router.get('/extension/whoami/', auth=ExtensionTokenAuth(), response=ExtensionTokenRow)
def extension_whoami(request):
    """The extension's "is my token still good" probe — one cheap authenticated call it
    can make before showing a Build button that would 401."""
    row = request.auth
    return ExtensionTokenRow(
        id=row.id,
        token_prefix=row.token_prefix,
        label=row.label,
        created_at=row.created_at.isoformat(),
        last_used_at=row.last_used_at.isoformat() if row.last_used_at else None,
        expires_at=row.expires_at.isoformat(),
    )


@router.get('/extension/site/', auth=ExtensionTokenAuth(), response=ExtensionSiteOut)
def extension_site(request, origin: str = ''):
    """WHICH PROJECT OWNS THIS TAB — the panel's probe, one per tab switch.

    Resolution goes through `resolve_origin` and nowhere else. Re-implementing the
    ProjectSiteOrigin lookup here would be four lines and would drop at least one of the
    four things that function's docstring says are load-bearing (access_q, .distinct(),
    the explicit soft-delete guard, normalization) — and a read route that answers
    "connected" where the build route answers 404 is worse than no panel at all.

    NOT LOGGED, deliberately. This fires on every tab change, so an info line carrying
    `origin` would accumulate a browsing history of the designer's day in the application
    log — a surveillance record nobody asked for, in a file with a much wider audience
    than the tabs it describes. The build route logs an origin only on a project_hint
    MISMATCH, which is a rare security-relevant event and not a traversal.

    No `Cache-Control: no-store` either: unlike the mint route there is no secret in this
    body, and the answer is public to anyone holding the token that just proved it.
    """
    resolved = resolve_origin(request.auth.user, origin)
    if resolved is None:
        # 404 for BOTH "nobody has claimed this" and "claimed by a project you cannot
        # reach", NEVER 403 (api.py's house rule, R181). The SAME SENTENCE as
        # submit_extension_build's refusal, on purpose: a panel that says "not connected"
        # while Build says something else sends the designer looking for the difference.
        raise HttpError(404, 'No project is connected to this site.')
    project, origin_row = resolved
    return ExtensionSiteOut(
        project_id=project.id,
        project_name=project.name,
        github_repo=project.github_repo,
        # THE ORIGIN'S BRANCH WINS. One project commonly serves staging and prod from two
        # origins, and the branch a build targets is a property of the deployment the
        # designer is looking at, not of the repo. `project.default_branch` is the fallback
        # for a claim saved with a blank one — never the other way round, or claiming
        # staging would silently ship marks to whatever prod builds from.
        default_branch=origin_row.default_branch or project.default_branch,
    )
