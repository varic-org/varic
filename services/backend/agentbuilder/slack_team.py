"""A pasted Slack bot token binds the team Slack names for it -- never one the client names.

ONE rule for both pastes -- the Integrations form (`bind`) and a workspace's own Slack app
(`devtools.agents_socket.save`) -- and the one OAuth follows (R617): one Slack team per Varic
workspace, and a workspace holds one team. This module OWNS the refusal (`Refused`) and the
binding check; devtools imports them from here, never the other way round.
"""

from ninja.errors import HttpError

from .slack import SlackClient, SlackError

BOT_REFUSED = 'Slack didn’t accept the bot token.'
#: R617's words (`team_bound_elsewhere`): one Slack team, one Varic workspace.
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
    """Whether a live row of ANOTHER workspace holds Slack team `team_id`. An expired row binds nothing (`api_workflow_slack_oauth`
    asks the same). Only this backend's rows: the Cloud and This computer connections are two
    Slack apps, so one Slack workspace may be connected on both."""
    from credentials_core import row_state, usable
    from devtools.local_box import plane

    from .models import Connection

    rows = Connection.objects.filter(integration='slack', public_config__team_id=team_id)
    others = rows.exclude(workspace=workspace)
    return any(usable(row_state(c.public_config, 'slack', plane())) for c in others)


def connection_for(team_id):
    """The workspace's Slack Connection for Slack team `team_id`, else (no team named) the sole
    one. Never guesses across workspaces. Only a workspace's row (`project` NULL) acts."""
    from credentials_core import row_state, usable
    from devtools.local_box import plane

    from .models import Connection

    # Only a row that may act: turned on, its grant alive, and stamped with a team (a row
    # with no team cannot be reached by Slack's revoke, so it must not route either).
    conns = [
        c
        for c in Connection.objects.filter(integration='slack', enabled=True, project__isnull=True)
        if usable(row_state(c.public_config, 'slack', plane()))
        and (c.public_config or {}).get('team_id')
    ]
    if team_id:
        matches = [c for c in conns if (c.public_config or {}).get('team_id') == team_id]
        if len(matches) > 1:
            print(
                f'[slack] AMBIGUOUS: {len(matches)} connections claim team {team_id} — refusing',
                flush=True,
            )
        # A team this backend holds no row for is never routed to the only connection there is.
        return matches[0] if len(matches) == 1 else None
    return conns[0] if len(conns) == 1 else None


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


def bind(c, workspace, before: dict) -> None:
    """Stamp `c` with the team of its bot token when that token is new (not `before`'s, the
    secrets it had)."""
    token = (c.secret_config or {}).get('bot_token') or ''
    if not token or token == before.get('bot_token'):
        return
    held = c.public_config or {}
    try:
        stamp = team_for(token, workspace, held.get('team_id'))
        stamp.pop('scopes')
        stamp.pop('bot_id')
        c.public_config = {**held, **stamp}
    except ValueError as exc:
        raise HttpError(400, str(exc)) from None
