"""Project-wide middleware.

Kept deliberately small: anything here runs on every request, so a thing only
earns a place if it cannot live in a view or an auth class.
"""

from django.middleware.csrf import get_token

#: Answers that are the same for every caller and cacheable: a cookie on them would make a
#: shared cache refuse them (or worse, keep one caller's), and nothing behind them mutates.
#: Matched against `path_info`, the path the URL resolver routes on (no SCRIPT_NAME prefix).
COOKIELESS = frozenset({'/api/version/'})


class Cookieless:
    """No cookie leaves on a `COOKIELESS` path, whoever asks.

    First in MIDDLEWARE, so its response phase runs LAST: after SessionMiddleware, which on
    hosted (`SESSION_SAVE_EVERY_REQUEST`) re-sends a signed-in browser's `sessionid` on every
    response, and after CsrfViewMiddleware. The session row is still saved; only the cookie,
    which the browser already holds, stays home.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.path_info in COOKIELESS:
            response.cookies.clear()
        return response


class SeedCsrfCookieMiddleware:
    """Hand the browser a CSRF token on any safe API read.

    django-ninja marks every operation `csrf_exempt` and performs the check inside
    `SessionAuth` instead, so `CsrfViewMiddleware` never seeds the cookie on its
    own for API traffic. Without this, a browser holding a session created BEFORE
    CSRF enforcement was switched on has a `sessionid` but no `csrftoken` — its
    next mutation would 403 with no way to recover except logging out. Calling
    `get_token()` on a safe method marks the request so `CsrfViewMiddleware`'s
    response phase writes the cookie, which means the token arrives on the page's
    first read and the rollout needs no coordinated client/server flip.

    Safe methods only: this seeds the token, it never bypasses the check.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if (
            request.method in ('GET', 'HEAD', 'OPTIONS')
            and request.path.startswith('/api/')
            and request.path_info not in COOKIELESS
        ):
            get_token(request)
        return self.get_response(request)
