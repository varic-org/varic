"""A chat with no project -- the workspace AI Chat (R556, R560): what it runs on and says.

It spends the WORKSPACE's keys (CONTRACT.md D3: `credresolve` with no project, and on hosted
never a key from the server's environment), reads no code (there is no
repo and no box), and may still consult the workspace's own connections and the files sent
with it. Plan and Review build on a project's repo and board, so they are refused by name.
"""

from ninja.errors import HttpError

from credentials_core import ANTHROPIC

from . import local_box, model_catalog_gen, subscription_llm
from .credresolve import (
    TEAM,
    anthropic_key_for,
    holds_any_ai,
    project_holding_ai,
    resolved_keys,
    subscription_token_for,
)

NEEDS_PROJECT = 'Plan and Review work on a project. Open this chat from a project to use them.'
NO_KEY = (
    'No Anthropic API key set for this workspace. Add one in Workspace settings → AI providers.'
)


def assert_mode(mode) -> None:
    if mode in ('plan', 'review'):
        raise HttpError(400, NEEDS_PROJECT)


def resolve_model(model_id, workspace) -> str:
    """The named model, else the workspace's default (`chat_modes.chat_default_model`): the
    cheap tier of the workspace harness's vendor -- never a vendor nobody chose. With no
    default the send is refused before any row, naming no vendor (`chat_modes.no_ai`)."""
    from .api import chat_modes

    model_id = (model_id or '').strip()
    if model_id:
        return model_id
    found = chat_modes.chat_default_model(None, workspace)
    if found:
        return found
    held = holds_any_ai(None, workspace=workspace)
    found = None if held else project_holding_ai(workspace)
    elsewhere = (found[0].name, found[1]) if found else None
    raise HttpError(400, chat_modes.no_ai(held=held, elsewhere=elsewhere))


def holds_subscription(workspace, model) -> bool:
    """On this computer, whether a Claude model's turn spends the workspace's Claude
    subscription (decisions #2: a subscription is the workspace's, as keys are): it holds
    one and no just-me Anthropic key. Just me before the team, as `model_access_of`: the
    team's key never outranks a sign-in here; with neither just-me, `claude_key` spends it."""
    return bool(
        local_box.on_this_computer()
        and model_catalog_gen.dialect_for(model) == 'claude'
        and subscription_token_for(None, workspace=workspace)
        and resolved_keys(None, workspace=workspace).get(ANTHROPIC, ('', TEAM))[1] == TEAM
    )


def subscription(workspace, model):
    """The workspace's Claude subscription token for this turn (`holds_subscription`), else
    None and the turn spends a key. Refused like a project's when both CLI turns are taken."""
    if not holds_subscription(workspace, model):
        return None
    token = subscription_llm.credential(None, workspace)
    subscription_llm.reserve().release()
    return token


def claude_key(workspace) -> str:
    """The Anthropic key this workspace's chat spends -- a clean 400 before any row when none."""
    key = anthropic_key_for(None, workspace=workspace)
    if not key:
        raise HttpError(400, NO_KEY)
    return key
