"""What a connection form may say about a sign-in: nothing. Only signing in (`flow`) writes
that a row is signed in, by whom, and with which tokens — create, edit and the sign-in start
share these checks so no door forgets one.
"""

from ninja.errors import HttpError

from credentials_core import Verdict, stamps
from credentials_core.provenance import AUTH, OAUTH
from devtools.connection_scope import judged_address

from .flow import MOVED, PENDING


def workspace_for(request, data):
    """The workspace a new row goes in, or 404."""
    from .. import api_workflow_connections as conns

    _project, workspace = conns._scope(request, data.project_id, data.workspace_id)
    if workspace is None:
        raise HttpError(404, 'This project is in no workspace.')
    return workspace


def refuse_address(public) -> str:
    """Raises the refusal for this address; else the note to show under it, or ''."""
    why, note = judged_address(public)
    if why:
        raise HttpError(422, why)
    return note


def refuse_sign_in(data) -> None:
    """Sign-in tokens are written by signing in, never by a form."""
    if any((data.secrets or {}).get(k) for k in (OAUTH, PENDING)):
        raise HttpError(422, 'A sign-in is made by connecting, not by editing it.')


def form_public(public) -> dict:
    """`public` without the keys only the sign-in flow writes."""
    return {k: v for k, v in (public or {}).items() if k not in (AUTH, OAUTH)}


def signed_in(public) -> bool:
    return (public or {}).get(AUTH) == 'oauth'


def unsign_moved(c, now) -> None:
    """A signed-in row whose address moved: its grant is for the old server, so it goes, and
    the row asks to be connected again (`flow.MOVED`)."""
    secret = c.secret_config
    for key in (OAUTH, PENDING):
        secret.pop(key, None)
    c.secret_config = secret
    public = {k: v for k, v in c.public_config.items() if k != OAUTH}
    c.public_config = {**public, **stamps(Verdict(False, None, MOVED), now)}
