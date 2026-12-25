"""Connecting a workspace's own Teams bot: App ID, Tenant ID and client secret, checked by
fetching the bot's token from Microsoft. One rule for both ways in -- the Teams dialog (`save`)
and the generic Integrations save (`bind`): one tenant per workspace, a tenant in one workspace
(R617), and never on a personal workspace, which Microsoft cannot reach."""

from __future__ import annotations

import re

from . import agents_teams, local_box, teams_client

GUID = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$', re.I)
SHARED_TENANTS = frozenset({'common', 'organizations', 'consumers', 'botframework.com'})
PERSONAL = ('Teams needs a server Microsoft can reach, so it works in a Cloud workspace, not a '
            'personal one. Set it up in a Cloud workspace.')  # fmt: skip
BOUND_ELSEWHERE = ('This Microsoft tenant is already connected to another Varic workspace. '
                   'Disconnect it there first, then try again.')  # fmt: skip
APP_TAKEN = ('This Teams bot is already connected to another Varic workspace. Use a separate bot '
             'for each workspace.')  # fmt: skip
FIXED = 'The Teams bot and tenant are set by connecting Teams, not by editing them.'
#: Written only from what Microsoft sends (`agents_teams_in`), never from a form.
SERVER_WRITTEN = ('service_url', 'teams', 'installed_by', 'rsc', 'groups')
OTHER_TENANT = ('This workspace is connected to another Microsoft tenant. Disconnect it first: a '
                'workspace holds one.')  # fmt: skip
#: Entra's AADSTS codes -> (the field to fix, what to say).
REFUSALS = {
    '7000215': ('secret', 'Microsoft didn’t accept the client secret.'),
    '7000222': ('secret', 'This client secret has expired. Create a new one and paste its Value.'),
    '700016': ('app_id', 'Microsoft has no app with this App ID in this tenant.'),
    '90002': ('tenant_id', 'Microsoft has no tenant with this Tenant ID.'),
    '900023': ('tenant_id', 'That isn’t a valid Tenant ID.'),
}
SECRET_ID = 'That’s the Secret ID. Copy the secret’s Value instead.'


class Refused(ValueError):
    """A connect Microsoft (or its shape) refuses: `field` names the part to fix -- `app_id`,
    `tenant_id`, `secret`, `taken`, `other_tenant` or `workspace`."""

    def __init__(self, field: str, message: str, microsoft: str = ''):
        super().__init__(message)
        self.field, self.microsoft = field, microsoft

    def body(self) -> dict:
        return {'detail': str(self), 'code': self.field, 'microsoft': self.microsoft}


def check(app_id: str, tenant_id: str, secret: str, workspace, held_tenant: str | None) -> None:
    """Refused unless this is a single-tenant bot Microsoft gives a token for, in a tenant no
    other workspace holds, on a workspace that may have Teams."""
    if local_box.on_this_computer():
        raise Refused('workspace', PERSONAL)
    if tenant_id.lower() in SHARED_TENANTS:
        raise Refused('tenant_id', 'Varic needs a single-tenant bot: paste your Directory '
                      '(tenant) ID, not a shared one.')  # fmt: skip
    if not GUID.match(app_id):
        raise Refused('app_id', 'An App ID looks like 00000000-0000-0000-0000-000000000000.')
    if not GUID.match(tenant_id):
        raise Refused('tenant_id', 'A Tenant ID looks like 00000000-0000-0000-0000-000000000000.')
    if not secret:
        raise Refused('secret', 'Paste the client secret’s Value.')
    if agents_teams.bound_elsewhere(tenant_id, workspace):
        raise Refused('taken', BOUND_ELSEWHERE)
    if agents_teams.app_elsewhere(app_id, workspace):
        raise Refused('taken', APP_TAKEN)
    if held_tenant and held_tenant != tenant_id:
        raise Refused('other_tenant', OTHER_TENANT)
    try:
        teams_client.token(tenant_id, app_id, secret, fresh=True)
    except teams_client.TeamsError as exc:
        field, said = REFUSALS.get(exc.code, ('secret', f'Microsoft refused: {exc}'))
        if exc.code == '7000215' and GUID.match(secret):
            said = SECRET_ID
        raise Refused(field, said, str(exc)) from None


def row(workspace):
    from agentbuilder.models import Connection

    from .credresolve.store import scope_q

    return Connection.objects.filter(scope_q(None, workspace), integration='teams').first()


def save(project, user, app_id: str, tenant_id: str, secret: str, workspace=None) -> dict:
    """Connect the workspace's own Teams bot, or disconnect Teams (all three blank). A blank
    secret on a saved bot keeps the stored one. A reconnect resets "Waiting for Teams": it is
    Connected again only once Teams reaches this server."""
    from agentbuilder.models import Connection

    from . import teams_status

    workspace = workspace if workspace is not None else project.workspace
    conn = row(workspace)
    if not (app_id or tenant_id or secret):
        if conn is not None:
            conn.delete()
        return teams_status.status(project, workspace)
    held = (conn.public_config or {}) if conn is not None else {}
    if not secret and held.get('app_id') == app_id:
        secret = (conn.secret_config or {}).get('client_secret') or ''
    check(app_id, tenant_id, secret, workspace, held.get('tenant_id'))
    if conn is None:
        conn = Connection(owner=user, workspace=workspace, integration='teams', name='Teams')
    pub = {k: v for k, v in held.items() if k not in ('grant_expired', 'validation_error')}
    if held.get('app_id') != app_id:
        pub = {k: v for k, v in pub.items() if k not in ('teams', 'service_url', 'rsc', 'groups')}
        conn.listened_at = None
    conn.public_config = {**pub, 'tenant_id': tenant_id, 'app_id': app_id,
                          'bot_name': pub.get('bot_name') or 'Varic'}  # fmt: skip
    conn.secret_config = {'client_secret': secret}
    conn.listen_error, conn.enabled = '', True
    conn.save()
    return teams_status.status(project, workspace)


def bind(conn, workspace, before: dict) -> None:
    """The generic Integrations save of a Teams row. A new row passes `check`; an edit may not
    change its bot or tenant (only connecting Teams sets them), and a new secret is asked of
    Microsoft. What Teams itself told us (`SERVER_WRITTEN`) is never taken from the form."""
    from ninja.errors import HttpError

    from agentbuilder.models import Connection

    stored = {}
    if conn.pk:
        stored = Connection.objects.filter(pk=conn.pk).values_list('public_config', flat=True)[0]
        stored = stored or {}
    pub = {k: v for k, v in (conn.public_config or {}).items() if k not in SERVER_WRITTEN}
    conn.public_config = {**pub, **{k: stored[k] for k in SERVER_WRITTEN if k in stored}}
    if conn.pk and any(pub.get(k) != stored.get(k) for k in ('tenant_id', 'app_id')):
        raise HttpError(422, FIXED)
    secret = (conn.secret_config or {}).get('client_secret') or ''
    try:
        if conn.pk and secret and secret == before.get('client_secret'):
            if local_box.on_this_computer():
                raise Refused('workspace', PERSONAL)
            if agents_teams.bound_elsewhere(pub.get('tenant_id', ''), workspace):
                raise Refused('taken', BOUND_ELSEWHERE)
            return
        check(str(pub.get('app_id') or ''), str(pub.get('tenant_id') or ''), secret, workspace,
              None)  # fmt: skip
    except Refused as exc:
        raise HttpError(400, str(exc)) from None
