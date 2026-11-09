from ninja.security import SessionAuth


class StaffSessionAuth(SessionAuth):
    """Staff-only Django session auth for the ops console.

    Fail-closed: only an authenticated staff user passes. This namespace must
    NEVER accept a project runner_token or host provision token — it deliberately
    does not extend HttpBearer, so a bearer credential cannot authenticate here.
    """

    def authenticate(self, request, key):
        user = getattr(request, 'user', None)
        if user is not None and user.is_authenticated and user.is_staff:
            return user
        return None
