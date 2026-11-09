"""The desktop profile's answer to "the database is busy": 503 JSON, not an HTML error page.

SQLite has one writer. A request that waits out the 30-second busy timeout behind another
write fails with `OperationalError: database is locked`, in one of two places (both
reproduced with a 40-second hold, 2026-10-05):

- in the view. django-ninja re-raises what it does not handle, and Django answered with
  its HTML "Server Error (500)" page;
- in the session save, AFTER the view returned. `SessionMiddleware.process_response`
  writes the session row, the database backend turns any `DatabaseError` on that write
  into `UpdateError`, and the middleware turns that into `SessionInterrupted` — Django's
  HTML "Bad Request (400)" page, for a request that was not bad.

The second is why this subclasses `SessionMiddleware` rather than standing beside it:
Django converts an exception to a response at each middleware's boundary, so nothing
outside `SessionMiddleware` ever sees that one as an exception.

Listed in `settings_desktop.MIDDLEWARE` only, in place of Django's `SessionMiddleware`.
Requests only: a lock error inside a background task or the scheduler never passes
through here and is logged by `core/background.py` with its traceback.

    infra/scripts/backend_tests_sqlite.sh core.tests.test_desktop_http
"""

import logging

from django.contrib.sessions.exceptions import SessionInterrupted
from django.contrib.sessions.middleware import SessionMiddleware
from django.db import OperationalError
from django.http import JsonResponse

log = logging.getLogger('varic.http')

RETRY_AFTER_SECONDS = 2
BUSY = {
    'code': 'busy',
    'detail': 'The app is busy saving something else. Try again in a moment.',
}


def is_locked(exc) -> bool:
    """True when `exc`, or anything it was raised from or while handling, is SQLite's
    "database is locked" (also "database table is locked")."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, OperationalError) and 'locked' in str(exc):
            return True
        exc = exc.__cause__ or exc.__context__
    return False


def busy_response(request, where):
    log.warning(
        '503 busy: %s %s (database is locked, in the %s)', request.method, request.path, where
    )
    response = JsonResponse(BUSY, status=503)
    response['Retry-After'] = str(RETRY_AFTER_SECONDS)
    # The line above is the log; without this Django adds an ERROR for every 5xx.
    response._has_been_logged = True
    return response


class BusySessionMiddleware(SessionMiddleware):
    def process_exception(self, request, exception):
        if is_locked(exception):
            return busy_response(request, 'view')
        return None

    def process_response(self, request, response):
        try:
            return super().process_response(request, response)
        except (SessionInterrupted, OperationalError) as exc:
            if not is_locked(exc):
                raise
            return busy_response(request, 'session save')
