"""Email-as-identity authentication.

Django's `ModelBackend` matches on `username`. This codebase treats the email
address as the identity — signup asks for one and nothing else — so the two
disagreed and an account created through signup could never be signed into with
the address the person typed (signup derived `alice` from
`alice@example.com`; login looked for whatever was typed as a username).

`EmailBackend` closes that by resolving the user from `auth_user.email`,
case-insensitively. Migration `0089` additionally sets `username = email` for
every account that has one, so the two identities agree from here on; the backend
does not depend on that having happened, which is what makes the ordering safe.

`ModelBackend` stays registered AFTER this one. Removing it would lock the
project out of `/admin`, which posts a username field, and would strand the four
local accounts that have no email at all.
"""

from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend


class EmailBackend(ModelBackend):
    """Resolve a user by case-insensitive email, then verify the password.

    Two properties this must hold, both of which are easy to lose:

    * **Timing.** A miss runs the hasher anyway (`User().set_password`) exactly as
      Django's own `ModelBackend` does. Without it, "no such address" returns in
      microseconds and "wrong password" takes a bcrypt/PBKDF2 round, which is a
      readable oracle for whether an address has an account here.
    * **Ambiguity refuses.** If more than one row matches the address, nobody is
      authenticated. Picking "the first" would hand whoever typed the password a
      coin-flip between two real accounts. Migration 0089 plus the case-insensitive
      unique index make this unreachable in a healthy database; it exists because
      the consequence of being wrong is silently signing someone into an account
      that is not theirs.
    """

    def authenticate(self, request, username=None, password=None, email=None, **kwargs):
        UserModel = get_user_model()
        address = (email or username or '').strip()
        if not address or not password:
            # Still pay the hash cost: an empty/absent field must not be the fast path.
            UserModel().set_password(password)
            return None

        # Slice to 2 — we only need to know "exactly one", never the full set.
        matches = list(UserModel._default_manager.filter(email__iexact=address)[:2])
        if len(matches) != 1:
            UserModel().set_password(password)
            return None

        user = matches[0]
        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
