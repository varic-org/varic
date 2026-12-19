"""A workspace's model keys and ChatGPT sign-in (CONTRACT.md D3): what every project in it
spends when it holds none of its own, and what work with no project spends. Any ACTIVE member
manages them; a project's own keys (`/projects/{id}/credentials/`) stay its override.

`router` IS api.py's router, so these routes register on import (`api/__init__.py`'s tail).
"""

from django.db import transaction
from ninja import Body
from ninja.errors import HttpError

from .. import api, workspace_keys
from ..harness.autopick import after_connect
from .members import _workspace_member_or_403

router = api.router


def _call(fn, *args):
    try:
        return fn(*args)
    except PermissionError as exc:
        raise HttpError(403, str(exc)) from None
    except ValueError as exc:
        raise HttpError(400, str(exc)) from None


@router.get('/workspaces/{workspace_id}/ai-keys/')
def get_workspace_keys(request, workspace_id: int):
    """The providers this workspace holds a key for: names only, never a key."""
    workspace = _workspace_member_or_403(request, workspace_id).workspace
    return {
        **workspace_keys.out(request.user, workspace),
        'chatgpt_account': _chatgpt_account(workspace),
    }


@router.put('/workspaces/{workspace_id}/ai-keys/')
def save_workspace_key(request, workspace_id: int, data: dict = Body(...)):
    """{provider, key}: one key for the whole workspace, checked with its vendor first.
    {keys: {provider: key, ...}}: several in ONE write that lands whole or not at all -- the
    create wizard's keys, never split between the workspace and a project, never racing each
    other on the one `WorkspaceCredential` row."""
    workspace = _workspace_member_or_403(request, workspace_id).workspace
    keys = data.get('keys')
    if keys is None:
        provider = data.get('provider')
        out = _call(workspace_keys.save, request.user, workspace, provider, data.get('key'))
    else:
        if not isinstance(keys, dict) or not keys:
            raise HttpError(400, 'Pick a provider and paste its API key.')
        out = _call(_save_all, request.user, workspace, keys)
        provider = next(iter(keys))
    after_connect(request, str(provider), workspace=workspace)
    return out


def _save_all(user, workspace, keys: dict) -> dict:
    # Every vendor check first: a transaction open across them holds the desktop's SQLite
    # write lock for each round-trip.
    checked = {p: workspace_keys.check(user, workspace, p, k) for p, k in keys.items()}
    with transaction.atomic():
        for provider, key in checked.items():
            workspace_keys.write(user, workspace, provider, key)
    return workspace_keys.out(user, workspace)


@router.delete('/workspaces/{workspace_id}/ai-keys/{provider}/')
def remove_workspace_key(request, workspace_id: int, provider: str):
    workspace = _workspace_member_or_403(request, workspace_id).workspace
    return _call(workspace_keys.remove, request.user, workspace, provider)


@router.post('/workspaces/{workspace_id}/ai-keys/{provider}/check/')
def check_workspace_key(request, workspace_id: int, provider: str):
    """Check now: ask the vendor whether the workspace's key works -- {ok, at, error}."""
    workspace = _workspace_member_or_403(request, workspace_id).workspace
    return _call(workspace_keys.recheck, request.user, workspace, provider)


@router.get('/workspaces/{workspace_id}/my-github/')
def get_my_github(request, workspace_id: int):
    """The person's own GitHub on this computer (the desktop app only): {connected, state, error}."""
    workspace = _workspace_member_or_403(request, workspace_id).workspace
    return _call(workspace_keys.my_github, request.user, workspace)


@router.put('/workspaces/{workspace_id}/my-github/')
def save_my_github(request, workspace_id: int, data: dict = Body(...)):
    """{token}: the person's own GitHub, kept on this computer. Hosted refuses it."""
    workspace = _workspace_member_or_403(request, workspace_id).workspace
    return _call(workspace_keys.save_my_github, request.user, workspace, data.get('token'))


@router.delete('/workspaces/{workspace_id}/my-github/')
def remove_my_github(request, workspace_id: int):
    workspace = _workspace_member_or_403(request, workspace_id).workspace
    return _call(workspace_keys.remove_my_github, request.user, workspace)


def _chatgpt_account(workspace) -> str:
    from .. import agents_chatgpt  # lazy: it loads the codex harness

    text = agents_chatgpt.stored(None, workspace)
    return (agents_chatgpt.account(text) or 'signed in') if text else ''


@router.post('/workspaces/{workspace_id}/chatgpt/login/')
def workspace_chatgpt_login(request, workspace_id: int):
    """Start a ChatGPT sign-in for the whole workspace: {login_id, url, code}."""
    from .. import agents_chatgpt  # lazy: it loads the codex harness

    workspace = _workspace_member_or_403(request, workspace_id).workspace
    return _call(agents_chatgpt.start, None, workspace)


@router.get('/workspaces/{workspace_id}/chatgpt/login/{login_id}/')
def workspace_chatgpt_login_status(request, workspace_id: int, login_id: str):
    """{state: pending | done | failed | expired, account?, error?}."""
    from .. import agents_chatgpt  # lazy: it loads the codex harness

    workspace = _workspace_member_or_403(request, workspace_id).workspace
    state = agents_chatgpt.status(None, login_id, workspace)
    if state.get('state') == 'done':
        after_connect(request, 'chatgpt', workspace=workspace)
    return state


@router.delete('/workspaces/{workspace_id}/chatgpt/')
def workspace_chatgpt_sign_out(request, workspace_id: int):
    from .. import agents_chatgpt  # lazy: it loads the codex harness

    workspace = _workspace_member_or_403(request, workspace_id).workspace
    agents_chatgpt.sign_out(None, workspace)
    return {'signed_out': True}
