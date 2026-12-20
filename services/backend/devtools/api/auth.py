"""Sign in, sign out, /me, sign up and email verification.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

import secrets
import unicodedata

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth import login as auth_login
from django.db import transaction
from django.db.models import Q
from django.middleware.csrf import get_token
from ninja.errors import HttpError

from .. import api, setup_flag
from ..models import EmailVerification, Workspace, WorkspaceInvite
from ..schemas import (
    CloudSessionOut,
    LoginRequest,
    SignupOut,
    SignupRequest,
    UserOut,
    VerifyEmailRequest,
)
from .core_accounts import (
    admitted_by_staff,
    create_account,
    issue_verification,
    open_session,
    require_csrf,
)

router = api.router


# ── Auth endpoints ─────────────────────────────────────────────────────────────


@router.get('/csrf/', auth=None)
def csrf_bootstrap(request):
    """Hand out a CSRF token before there is a session to authenticate with.

    A browser landing straight on /login has never made an authenticated read, so
    SeedCsrfCookieMiddleware has not fired for it. The SPA and the desktop proxy
    call this once before POSTing credentials."""
    get_token(request)
    return {'ok': True}


@router.post('/login/', response={200: UserOut, 401: None}, auth=None)
def login(request, data: LoginRequest):
    require_csrf(request)
    # `email=` and NOT `username=`, deliberately. Passing the address as `username`
    # would let ModelBackend answer after EmailBackend refused an ambiguous address
    # — and since usernames now ARE emails, that is exactly the coin-flip between
    # two real accounts the ambiguity guard exists to prevent.
    address = (data.email or data.username or '').strip()
    user = authenticate(request, email=address, password=data.password)
    if user is None:
        # One answer for every failure. "No such address" and "wrong password" must
        # be indistinguishable or this endpoint enumerates who has an account here.
        return 401, None
    open_session(request, user)
    return 200, UserOut(
        id=user.id, username=user.username, email=user.email, is_staff=user.is_staff
    )


@router.get('/me/', response=UserOut)
def me(request):
    u = request.user
    return UserOut(
        id=u.id,
        username=u.username,
        email=u.email,
        is_staff=u.is_staff,
        email_verified=api._email_verified(u),
        # Read straight off the constant the chat loop itself checks (defined
        # further down this module). Two lists would drift, and the whole value
        # of the advertisement is that it is true.
        chat_modes=sorted(api.CHAT_MODES),
        # Read through the same `require_enabled` the container constructor calls, so the
        # advertisement and the refusal cannot disagree. Same rule as the line above it.
        setup_cage=setup_flag.cage_enabled(),
        has_usable_password=u.has_usable_password(),
    )


@router.post('/logout/', auth=None)
def logout(request):
    # auth=None is kept deliberately: an already-expired session must still be able
    # to log out cleanly (a 401 here would just confuse the SPA). The CSRF token is
    # what makes it un-forgeable, and an expired session still carries one.
    require_csrf(request)
    from django.contrib.auth import logout as auth_logout

    auth_logout(request)
    return {'ok': True}


@router.get('/cloud-session/', response=CloudSessionOut, auth=None)
def cloud_session(request):
    """Whether this browser holds a usable session, so the SPA's route gate can send
    a signed-out user to /login before it renders a signed-in surface.

    The desktop orchestrator answers the same path from its own varic.ai cookie, so
    the one frontend bundle gets the same answer whichever backend it is pointed at.

    `auth=None` is load-bearing, not tidiness: this must answer 200 in BOTH states.
    The gate reads a non-200 as "we could not ask" rather than "signed out" — that is
    what keeps a flaky network from being reported to the user as an expired session —
    so a 401 here would make every signed-out web user look like an unreachable
    backend and the "Your session ended." notice would never fire.
    """
    return CloudSessionOut(connected=request.user.is_authenticated)


# ── The desktop app's sign-in ─────────────────────────────────────────────────
# The backend inside the desktop app has one fixed user and no password to type: the app
# that started the server signs in with the token it started it with. Only the desktop
# profile defines `VARIC_HOST_TOKEN`, and the route below is REGISTERED only when it is
# set — on hosted there is no such path: a real 404, and nothing in the OpenAPI schema.

LOCAL_USER_EMAIL = 'local@desktop.invalid'  # `.invalid` can never be a real address
FIRST_WORKSPACE = 'My workspace'


def ensure_local_user():
    """The install's one user, created on first call with a proved address and its first
    workspace, "My workspace". Idempotent; once the user exists this is one read and no write. The account
    has no usable password, so `/login/` can never open it."""
    from .workspaces import ensure_first_workspace

    User = get_user_model()
    user = User.objects.filter(username=LOCAL_USER_EMAIL).first()
    if user is not None:
        return user
    from django.utils import timezone

    with transaction.atomic():
        # Read again under the write lock: two first calls at once make one user.
        user = User.objects.filter(username=LOCAL_USER_EMAIL).first()
        if user is None:
            user = User.objects.create_user(username=LOCAL_USER_EMAIL, email=LOCAL_USER_EMAIL)
            EmailVerification.objects.create(
                user=user,
                email=LOCAL_USER_EMAIL,
                token=secrets.token_urlsafe(32),
                verified_at=timezone.now(),
            )
            ensure_first_workspace(user, name=FIRST_WORKSPACE)
    return user


def require_host_token(request):
    """Pass only the app that started this server: `X-Varic-Host-Token` must equal the
    token it was started with. THE one compare, for every route that token opens
    (`local-session` below, `local_host.py`). 404 where the setting is absent, which is
    always the case on hosted; a wrong token and a missing one get the same 403."""
    expected = getattr(settings, 'VARIC_HOST_TOKEN', '')
    if not expected:
        raise HttpError(404, 'Not Found')
    supplied = request.headers.get('X-Varic-Host-Token', '')
    # `.isascii()` first: `compare_digest` raises on a non-ASCII str, which would be a 500
    # anyone could cause.
    if not (supplied.isascii() and secrets.compare_digest(supplied, expected)):
        raise HttpError(403, 'Forbidden')


def _local_session(request):
    """Sign the app in as the install's user. `X-Varic-Host-Token` must equal the token
    the server was started with.

    No CSRF check: the token is the proof. A hostile page cannot know it, and cannot send
    a custom header cross-site without a preflight this server does not grant. No rate
    limit either: the server binds 127.0.0.1 and the token is 32+ random characters. The
    token is never logged and never echoed; a wrong one and a missing one get the same 403.
    """
    require_host_token(request)
    user = ensure_local_user()
    auth_login(request, user, backend='devtools.auth_backends.EmailBackend')
    # Same reason as login(): the rotated CSRF token must ride on THIS response.
    get_token(request)
    return UserOut(id=user.id, username=user.username, email=user.email, is_staff=user.is_staff)


if getattr(settings, 'VARIC_HOST_TOKEN', ''):
    router.post('/auth/local-session/', response=UserOut, auth=None)(_local_session)


# ── Sign up + email verification ──────────────────────────────────────────────
# Accounts were minted by hand in Django admin until now. Opening this endpoint
# makes /signup/ the front door for the internet, which is why AUTH_PASSWORD_
# VALIDATORS were added in the same change — '1234' was a valid password here.
#
# Verification is not hygiene. Domain discovery tells a stranger which workspaces
# exist at a company, and a PROVED address is the only thing between that and a
# customer-list leak. An unverified account can sign in; it just cannot see or use
# anything domain-derived.


def _email_bypass() -> bool:
    """Whether a fixed development code is accepted instead of a mailed one.

    TWO conditions, and evaluated HERE rather than snapshotted in settings: this is a
    hole in the control that stops domain discovery leaking which workspaces exist at
    a customer, so it must be impossible to leave on by accident. One env var alone is
    one typo away from production treating 000000 as proof of owning any address.
    """
    from django.conf import settings as s

    return bool(getattr(s, 'VARIC_DEV_EMAIL_CODE', '')) and s.DEBUG


def _new_workspace_name(raw: str | None) -> str | None:
    """The name sign-up gives the workspace it creates; blank is none given. Control
    characters are refused as `bootstrap_admin` does: the name goes into mail subjects, and
    Postgres cannot store a NUL."""
    name = (raw or '').strip()
    longest = Workspace._meta.get_field('name').max_length
    if len(name) > longest:
        raise HttpError(400, f'A workspace name is at most {longest} characters.')
    if any(unicodedata.category(c) == 'Cc' for c in name):
        raise HttpError(400, 'A workspace name cannot contain control characters.')
    return name or None


@router.post('/signup/', response={200: SignupOut, 400: None, 403: dict}, auth=None)
def signup(request, data: SignupRequest):
    require_csrf(request)
    # Late-bound for the same reason projects.py does it: workspaces.py is a route
    # module, and api/__init__.py's tail IS the route-registration order — this module
    # is imported before it, so a top-level import would drag its routes forward.
    from .workspaces import ensure_first_workspace

    email = (data.email or '').strip().lower()
    if not email or '@' not in email:
        raise HttpError(400, 'Enter a valid email address.')
    # `username` is the storage for the address, and Django caps it at 150. Refusing
    # here is the honest failure: the alternative is an account whose username is a
    # truncated address, i.e. the identity mismatch this whole change removes.
    if len(email) > 150:
        raise HttpError(400, 'That email address is too long.')
    from django.conf import settings as dj_settings

    # Bound to the address: an invitation for someone else does nothing, which is what
    # makes a forwarded link harmless. Checked before the duplicate-address lookup so a
    # closed server answers every stranger the same way and enumerates no accounts.
    invite_only = dj_settings.VARIC_SIGNUP == 'invite'
    invite = None
    if data.invite_token:
        invite = (
            WorkspaceInvite.objects.select_related('created_by', 'workspace__created_by')
            .filter(token=data.invite_token)
            .first()
        )
        if not (invite and invite.is_usable() and invite.email.lower() == email):
            invite = None
    # Invite-only means a SERVER ADMIN admits people: anyone can own a workspace and
    # mint invites for it, so an invite counts only if a staff user sent it or it is for
    # a workspace a staff user created. Same 403 as no invite — no account leak.
    if invite_only and invite is not None and not admitted_by_staff(invite):
        invite = None
    if invite is None and invite_only:
        return 403, {
            'code': 'invite_required',
            'detail': 'This server is invite-only. Ask an admin for an invite link.',
        }
    workspace_name = None if invite is not None else _new_workspace_name(data.workspace_name)
    User = get_user_model()
    # Email is the identity, full stop. Case-insensitive so Octocat@ and octocat@
    # are one person. A case-insensitive unique index (migration 0089) backs this up
    # — the check below is the friendly message, the index is the guarantee.
    # `username__iexact` as well as email: a legacy account with no email can still
    # be squatting this address as its username, and username is unique — without
    # this the create below is an IntegrityError, i.e. a 500 on the front door.
    if User.objects.filter(Q(email__iexact=email) | Q(username__iexact=email)).exists():
        raise HttpError(400, 'That email is already registered. Sign in instead.')
    # ONE TRANSACTION FOR THE WHOLE ACCOUNT. The user row, the verification, the
    # redeemed invite and the personal workspace commit together or not at all.
    # They used to close after _issue_verification, which meant a failure in the
    # mint below (three slug collisions, any DB hiccup) left a committed User with
    # no membership and no session — and the retry got "That email is already
    # registered. Sign in instead." An account that exists, owns nothing, and can
    # never be signed up again is a front door nobody can open.
    with transaction.atomic():
        user, ev = create_account(email, data.password, invite)
        # Redeem the invitation the link carried. Until now this field was accepted and
        # silently discarded, so an invited person created an account in NO workspace and
        # was told it worked.
        if invite is not None:
            try:
                invite.redeem(user)
            except WorkspaceInvite.Gone:
                raise HttpError(400, 'That invitation is no longer valid.')
        # Every new account owns a workspace, so nobody is met by a create-or-join fork
        # before they can do anything. NOT for a redeemed invite: the invitee's home is
        # the team that invited them, and a second personal workspace would put a chooser
        # in front of the one person whose destination was never in doubt.
        ws = (
            None
            if invite is not None
            else ensure_first_workspace(user, name=workspace_name, slug_from_name=True)
        )
    # Sign them in, OUTSIDE the transaction — it writes a session, not account rows.
    # Without it the very next call — verifying the address we just mailed them about —
    # 401s, and the mandatory-session gate bounces a user who has been an account holder
    # for one millisecond straight back to /login.
    open_session(request, user, ws.id if ws is not None else None)
    return SignupOut(
        id=user.id,
        username=user.username,
        email=user.email,
        verification_required=not ev.is_verified,
        email_sent=getattr(ev, 'just_sent', False),
        dev_code=(ev.code if api._email_bypass() and not ev.is_verified else None),
    )


@router.post('/verify-email/', response={200: None, 400: None})
def verify_email(request, data: VerifyEmailRequest):
    """Accepts either the emailed link's token or the typed code. Attempts are
    capped — a 6-digit code is 10^6, which a script exhausts in minutes otherwise."""
    ev = EmailVerification.objects.filter(user=request.user).first()
    if ev is None:
        raise HttpError(400, 'Nothing to verify.')
    if ev.is_verified:
        return 200, None
    if ev.attempts >= 10:
        raise HttpError(400, 'Too many attempts. Request a new code.')
    supplied_token = (data.token or '').strip()
    supplied_code = (data.code or '').strip()
    ok = (supplied_token and secrets.compare_digest(supplied_token, ev.token)) or (
        supplied_code and secrets.compare_digest(supplied_code, ev.code)
    )
    if not ok:
        ev.attempts += 1
        ev.save(update_fields=['attempts', 'updated_at'])
        raise HttpError(400, 'That code is not right.')
    from django.utils import timezone

    ev.verified_at = timezone.now()
    ev.save(update_fields=['verified_at', 'updated_at'])
    return 200, None


@router.post('/verify-email/resend/', response=SignupOut)
def resend_verification(request):
    ev = issue_verification(request.user, request.user.email)
    return SignupOut(
        id=request.user.id,
        username=request.user.username,
        email=request.user.email,
        verification_required=not ev.is_verified,
        email_sent=getattr(ev, 'just_sent', False),
        dev_code=(ev.code if api._email_bypass() else None),
    )
