"""Where a sign-in comes back to, and where the browser lands after it.

On a server that is `PUBLIC_APP_URL`: the address people's browsers reach. On the desktop
app's own backend it is this machine's loopback port — the system browser that finished the
sign-in is on the same machine, and `PUBLIC_APP_URL` there names something else (the box LLM
proxy's base, `devtools.llm_tokens.base_urls`), so it is never changed for this.
"""

import os
from urllib.parse import urlencode

from django.conf import settings

CALLBACK_PATH = '/api/agent/workflow/connections/oauth/callback/'


def redirect_base():
    from devtools.local_box import on_this_computer

    if on_this_computer():
        return f'http://127.0.0.1:{os.environ["VARIC_PORT"]}'
    return settings.PUBLIC_APP_URL.rstrip('/')


def redirect_uri():
    return f'{redirect_base()}{CALLBACK_PATH}'


def landing(path, **query):
    """A page of the app this backend serves, with `query` minus the empty values."""
    q = urlencode({k: v for k, v in query.items() if v not in (None, '')})
    return f'{redirect_base()}{path}{"?" + q if q else ""}'
