"""A pasted Slack bot token binds the team Slack names for it -- never one the client names.

ONE rule for both pastes -- the Integrations form (`bind`) and the desktop's Slack app
(`devtools.agents_socket.save`) -- and the one OAuth follows (R617): one Slack team per Varic
workspace, and a workspace holds one team.
"""

from ninja.errors import HttpError

from .slack import SlackClient, SlackError


def team_for(token: str, workspace, held_team: str | None) -> dict:
    """`{team_id, team_name, bot_user_id}` Slack names for `token`, to stamp on the workspace's
    row. ValueError when Slack refuses the token, another workspace holds its team, or the row
    already holds `held_team`, another one."""
    from devtools.agents_socket import BOUND_ELSEWHERE, bound_elsewhere

    try:
        who = SlackClient(token).auth_test()
    except SlackError as exc:
        raise ValueError(f'Slack refused the bot token: {exc}.') from None
    # Two workspaces on one team: Slack's events could not tell whose they are.
    if bound_elsewhere(who['team_id'], workspace):
        raise ValueError(BOUND_ELSEWHERE)
    if held_team and held_team != who['team_id']:
        raise ValueError('This workspace is connected to another Slack workspace. '
                         'Disconnect it first: a workspace holds one.')  # fmt: skip
    return {'team_id': who['team_id'], 'team_name': who.get('team', ''),
            'bot_user_id': who.get('user_id', '')}  # fmt: skip


def bind(c, workspace, before: str = '') -> None:
    """Stamp `c` with the team of its bot token when that token is new (differs from `before`)."""
    token = (c.secret_config or {}).get('bot_token') or ''
    if c.integration != 'slack' or not token or token == before:
        return
    held = c.public_config or {}
    try:
        c.public_config = {**held, **team_for(token, workspace, held.get('team_id'))}
    except ValueError as exc:
        raise HttpError(400, str(exc)) from None
