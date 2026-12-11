"""A pasted Slack bot token binds the team Slack names for it -- never one the client names.

ONE rule for both pastes -- the Integrations form (`bind`) and a workspace's own Slack app
(`devtools.agents_socket.save`) -- and the one OAuth follows (R617): one Slack team per Varic
workspace, and a workspace holds one team. This module OWNS the refusal (`Refused`) and the
binding check; devtools imports them from here, never the other way round.
"""

from ninja.errors import HttpError

from .slack import SlackClient, SlackError

BOT_REFUSED = 'Slack didn’t accept the bot token.'
#: R617's words (`team_bound_elsewhere`): one Slack team, one Varic workspace -- on this
#: computer too, across the hosted workspaces it holds.
BOUND_ELSEWHERE = ('This Slack workspace is already connected to another Varic workspace. '
                   'Disconnect it there first, then try again.')  # fmt: skip


class Refused(ValueError):
    """A paste Slack (or its shape) refuses: `code` names which part to fix -- `bot_token`,
    `app_token`, `scopes`, `taken`, `app_taken` or `other_team` -- and `slack` is Slack's own
    word."""

    def __init__(self, code: str, message: str, slack: str = '', missing=()):
        super().__init__(message)
        self.code, self.slack, self.missing = code, slack, list(missing)

    def body(self) -> dict:
        return {'detail': str(self), 'code': self.code, 'slack': self.slack,
                'missing': self.missing}  # fmt: skip


def bound_elsewhere(team_id, workspace) -> bool:
    """Whether a live row of ANOTHER workspace -- another hosted workspace on this computer
    too -- holds Slack team `team_id`. An expired row binds nothing (`api_workflow_slack_oauth`
    asks the same). Only this backend's rows: the Cloud and This computer connections are two
    Slack apps, so one Slack workspace may be connected on both."""
    from django.db.models import Q

    from credentials_core import row_state, usable
    from devtools import this_computer
    from devtools.connection_scope import mode_of

    from .models import Connection

    rows = Connection.objects.filter(integration='slack', public_config__team_id=team_id)
    others = rows.exclude(Q(workspace=workspace) & this_computer.scope_q())
    return any(usable(row_state(c.public_config, 'slack', mode_of(None))) for c in others)


def team_for(token: str, workspace, held_team: str | None) -> dict:
    """`{team_id, team_name, bot_user_id}` Slack names for `token`, to stamp on the workspace's
    row. ValueError when Slack refuses the token, another workspace holds its team, or the row
    already holds `held_team`, another one."""
    client = SlackClient(token)
    try:
        who = client.auth_test()
    except SlackError as exc:
        raise Refused('bot_token', f'{BOT_REFUSED} Slack said {exc}.', str(exc)) from None
    # Two workspaces on one team: Slack's events could not tell whose they are.
    if bound_elsewhere(who['team_id'], workspace):
        raise Refused('taken', BOUND_ELSEWHERE, 'team_already_bound')
    if held_team and held_team != who['team_id']:
        raise Refused('other_team', 'This workspace is connected to another Slack workspace. '
                      'Disconnect it first: a workspace holds one.')  # fmt: skip
    return {'team_id': who['team_id'], 'team_name': who.get('team', ''),
            'bot_user_id': who.get('user_id', ''), 'bot_name': (who.get('user_id') and client.display_name(who['user_id'])) or who.get('user', ''),
            'bot_id': who.get('bot_id', ''), 'scopes': who.get('scopes')}  # fmt: skip


def bind(c, workspace, before: str = '') -> None:
    """Stamp `c` with the team of its bot token when that token is new (differs from `before`)."""
    token = (c.secret_config or {}).get('bot_token') or ''
    if c.integration != 'slack' or not token or token == before:
        return
    held = c.public_config or {}
    try:
        stamp = team_for(token, workspace, held.get('team_id'))
        stamp.pop('scopes')
        stamp.pop('bot_id')
        c.public_config = {**held, **stamp}
    except ValueError as exc:
        raise HttpError(400, str(exc)) from None
