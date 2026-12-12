"""Accounts: who may be created, when an address counts as proved, and signing a browser in.

One place for the rules sign-up, login and the invite page's join (R761) share, so the three
front doors cannot drift apart. Shared names are read as `api.<name>` where a test patches
them (`api._email_bypass`), never by value.
"""

import secrets

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth import login as auth_login
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.middleware.csrf import get_token
from ninja.errors import HttpError
from ninja.utils import check_csrf

from .. import api
from ..models import EmailVerification

BACKEND = 'devtools.auth_backends.EmailBackend'


def require_csrf(request) -> None:
    """CSRF gate for the `auth=None` mutations that cannot use SessionAuth's built-in one.

    login/logout are `auth=None` by necessity — you have no session yet, or you are
    throwing it away — and django-ninja only runs the CSRF check inside an auth
    class. Without this they stay the one pair of unprotected mutations: a hostile
    page could log you OUT, or silently log you IN to an account it controls so
    your next actions land in someone else's workspace.

    Callers get a token from GET /csrf/ (or any safe API read) first.
    """
    if check_csrf(request) is not None:
        raise HttpError(403, 'CSRF check failed')


def issue_verification(user, email: str) -> 'EmailVerification':
    from django.conf import settings as dj_settings

    # Never reissue against an address that is already proved. update_or_create
    # applies `defaults` on UPDATE as well as CREATE, so the `verified_at: None`
    # below would CLEAR the proof — meaning a resend un-verified a verified account,
    # and anything that called this merely to read the state destroyed it.
    proved = EmailVerification.objects.filter(user=user, email=email).first()
    if proved is not None and proved.is_verified:
        proved.just_sent = False
        return proved
    code = (
        dj_settings.VARIC_DEV_EMAIL_CODE
        if api._email_bypass()
        else f'{secrets.randbelow(1000000):06d}'
    )
    ev, _ = EmailVerification.objects.update_or_create(
        user=user,
        defaults={
            'email': email,
            'code': code,
            'token': secrets.token_urlsafe(32),
            'verified_at': None,
            'attempts': 0,
        },
    )
    from .. import mailer

    sent = False
    if mailer.is_configured():
        link = f'{dj_settings.PUBLIC_APP_URL}/verify-email?token={ev.token}'
        # Best-effort: a provider outage must not fail a signup that already
        # succeeded. The account exists and /verify-email/resend/ is the recovery.
        sent = mailer.send_verification_email(email, code, link)
    if not sent:
        # Also after a FAILED send: a broken provider must not lock a new user out, and
        # this line is the installer's recovery hint (`varic logs backend | grep code=`).
        api.logger.info('email verification for %s: code=%s', email, code)
    # Carried on the instance rather than the row: whether THIS attempt was accepted
    # is about the request, not durable state, and a resend re-answers it.
    ev.just_sent = sent
    return ev


def admitted_by_staff(invite) -> bool:
    """Invite-only means a SERVER ADMIN admits people: anyone can own a workspace and mint
    invites for it, so an invite counts only if a staff user sent it or it is for a
    workspace a staff user created."""
    by, owner = invite.created_by, invite.workspace.created_by
    return bool((by and by.is_staff) or (owner and owner.is_staff))


def address_proved(invite) -> bool:
    """Whether redeeming `invite` proves its address: only a staff-admitted invite on an
    invite-only server. In open mode any user can mint an invite to an address they don't
    control and copy the link, which would be a verified account for free."""
    return invite is not None and settings.VARIC_SIGNUP == 'invite' and admitted_by_staff(invite)


def mark_proved(user, email: str) -> 'EmailVerification':
    """Stamp the address proved. An existing proof is left exactly as it was."""
    from django.utils import timezone

    ev = EmailVerification.objects.filter(user=user).first()
    if ev is None:
        return EmailVerification.objects.create(
            user=user, email=email, token=secrets.token_urlsafe(32), verified_at=timezone.now()
        )
    if not ev.is_verified:
        ev.email, ev.verified_at = email, timezone.now()
        ev.save(update_fields=['email', 'verified_at', 'updated_at'])
    return ev


def create_account(email: str, password: str, invite=None):
    """A new user at `email` (already normalised), its password checked by every server
    validator against the address, and its verification: proved when `invite` proves it,
    else a code is issued. -> (user, ev). The caller owns the transaction.

    username IS the email: deriving one from the local part is what made accounts
    un-signin-able — the person typed an address, Django looked up `alice`."""
    from django.contrib.auth.password_validation import validate_password

    User = get_user_model()
    try:
        # An unsaved user with only the address set: the similarity validator checks
        # username first, and its message would then say "username" to someone who
        # only ever typed an email.
        validate_password(password or '', user=User(email=email))
    except DjangoValidationError as e:
        raise HttpError(400, ' '.join(e.messages))
    try:
        with transaction.atomic():
            user = User.objects.create_user(username=email, email=email, password=password)
    except IntegrityError:
        # A double submit, or a legacy account squatting the address as its username.
        raise HttpError(409, 'That email already has an account — sign in.')
    ev = mark_proved(user, email) if address_proved(invite) else issue_verification(user, email)
    return user, ev


def open_session(request, user, workspace_id: int | None = None) -> None:
    """Sign this browser in as `user`, optionally into `workspace_id`.

    The active workspace is written AFTER auth_login, never before: login() FLUSHes a
    session that already holds a DIFFERENT authenticated user — signing up in a browser
    someone else is signed into — and would drop it. auth_login rotates the CSRF token, so
    get_token() writes the new one on THIS response; the desktop orchestrator captures its
    cloud session from these Set-Cookie headers, so without it every desktop->cloud
    mutation 403s."""
    # create_user does not go through authenticate(), so there may be no backend to infer.
    auth_login(request, user, backend=getattr(user, 'backend', BACKEND))
    if workspace_id is not None:
        request.session['active_workspace_id'] = workspace_id
    get_token(request)
