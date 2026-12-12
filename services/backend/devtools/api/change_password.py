"""Change password for the signed-in user.

Its own module because auth.py sits near the 500-line wall. `router` IS api.py's
router, so importing this registers the route (see api/__init__.py's tail).
"""

from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from ninja.errors import HttpError

from .. import api
from ..schemas import ChangePasswordRequest

router = api.router

MAX_WRONG = 5
WINDOW_S = 15 * 60


@router.post('/change-password/')
def change_password(request, data: ChangePasswordRequest):
    user = request.user
    if not user.has_usable_password():
        raise HttpError(400, 'This account has no password to change.')
    key = f'change-password-wrong:{user.pk}'
    # Take the attempt slot BEFORE the slow hash check, so concurrent guesses can't all
    # read the same count. Per process (no shared CACHES): a multi-worker server caps at
    # MAX_WRONG per worker.
    cache.add(key, 0, WINDOW_S)
    if cache.incr(key) > MAX_WRONG:
        raise HttpError(429, 'Too many attempts. Try again later.')
    # 400, never 401: the SPA's axios interceptor sends every 401 to /login.
    if not user.check_password(data.current_password):
        raise HttpError(400, 'Current password is wrong.')
    try:
        cache.decr(key)  # right password: give the slot back
    except ValueError:
        pass  # key expired or culled mid-request: nothing to give back
    try:
        # Compare against the address only: the validator checks username first and
        # would say "username" to someone who only ever typed an email.
        validate_password(data.new_password, user=get_user_model()(email=user.email))
    except DjangoValidationError as e:
        raise HttpError(400, ' '.join(e.messages))
    user.set_password(data.new_password)
    user.save(update_fields=['password'])
    cache.delete(key)
    # Re-keys THIS session to the new hash; every other session's hash no longer matches.
    update_session_auth_hash(request, user)
    return {'ok': True}
