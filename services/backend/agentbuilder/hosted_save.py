"""Save and check for a connection to a server Varic RUNS (`integrations.hosted`): MongoDB's.

Called by both connection writers (`api_workflow_connections`) right before the row is saved.
Any other integration passes untouched. The check is the one a spawn makes
(`Hosted.check`), on this backend's plane: a private address is fine only where this backend
is the person's own computer (`local_box.on_this_computer`), as on every other source.

  - the user can change data on a Read only row, or the server is unreachable → 422 with the
    provider's sentence, and nothing is saved;
  - the server package is not on this machine yet → 424 `NOT_INSTALLED_STATUS`, which the
    desktop page answers by downloading it once and saving again.

What the row keeps is decided here, never by the form: `hosted`, `read_only` (a bool),
`hosts` (no credentials) and `no_access_control`, plus a passed check's stamp.
"""

from django.utils import timezone
from ninja.errors import HttpError

from credentials_core import Verdict, stamps
from integrations.hosted import HostedNotInstalled, hosted_for

NOT_INSTALLED_STATUS = 424
SECRET_KEY = 'connection_string'
NEEDS_SECRET = 'Connection string is required. Paste it and save again.'


def checked(c) -> None:
    """Check `c` (unsaved) if it is a hosted connection; raises the refusal, else stamps it."""
    provider = hosted_for(c.integration)
    if provider is None:
        return
    from devtools.local_box import on_this_computer

    secret = str((c.secret_config or {}).get(SECRET_KEY) or '').strip()
    if not secret:
        raise HttpError(422, NEEDS_SECRET)
    public = c.public_config or {}
    read_only = str(public.get('read_only', True)).strip().lower() not in ('false', '0')
    try:
        found = provider.check(secret, read_only, on_this_computer())
    except HostedNotInstalled as exc:
        raise HttpError(NOT_INSTALLED_STATUS, str(exc)) from None
    if found['refusal']:
        raise HttpError(422, found['refusal'])
    c.public_config = {
        **public,
        'hosted': provider.id,
        'read_only': read_only,
        'hosts': found['hosts'],
        'no_access_control': bool(found['no_access_control']),
        **stamps(Verdict(True, None, ''), timezone.now().isoformat()),
    }
