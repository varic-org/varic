"""What a person is sent about a connection that may be limited to chosen people: its kind,
who may use it, whether they may, and -- when they may not -- its row without its details. The
decisions are `devtools.connection_scope`'s; this file only shapes rows and says what may be
restricted.
"""

from credentials_core import INTEGRATIONS
from credentials_core.sources import hosted_id, is_source
from credentials_core.vendor_keys import VENDORS
from devtools import connection_scope
from integrations.hosted import hosted_for

SOURCE, DATABASE = 'source', 'database'
#: The accounts Varic reads for itself, for everyone: never a source, whatever their details.
ACCOUNTS = frozenset({*INTEGRATIONS, *VENDORS, 'slack'})
#: What a row closed to its reader still says of its config: enough to draw its logo.
SHOWN_CLOSED = ('preset', 'engine', 'hosted')

NOT_RESTRICTABLE = (
    'Only a source or a database can be limited to chosen people. {name} is used by Varic '
    "itself, outside any one person's turn."
)
IS_TRACKER = (
    '{name} is the tracker this workspace files and reads tickets with, which Varic does for '
    'everyone. Pick another tracker in Settings before limiting it.'
)
TRACKER_LIMITED = (
    '{name} is limited to chosen people, and a tracker works for everyone. Open it to everyone '
    'in Integrations first.'
)
NOT_CONNECTED = 'Connect it in Integrations first.'


def kind(connection) -> str:
    """'database' (one a server Varic runs reaches included), 'source', or '' for an account
    Varic reads for itself. Decided by what the row is, never by an address among its details."""
    row = {'public_config': connection.public_config, 'integration': connection.integration}
    if connection.integration == DATABASE or _hosted(row):
        return DATABASE
    return SOURCE if connection.integration not in ACCOUNTS and is_source(row) else ''


def _hosted(row) -> bool:
    return hosted_for(hosted_id(row)) is not None


def _preset(connection) -> str:
    return (connection.public_config or {}).get('preset') or ''


def refusal(connection) -> str:
    """Why this row may not be restricted; '' when it may. A source on the preset of the
    tracker the workspace picked, or of the one in effect, is refused on or off; which of two
    on one preset serves is only known by dialling, so both are."""
    if not kind(connection):
        return NOT_RESTRICTABLE.format(name=connection.name)
    from devtools import trackers

    workspace = connection.workspace
    serving = (trackers.tracker_for(workspace.issue_tracker), trackers.effective(None, workspace).tracker)  # fmt: skip
    if any(t and t.needs == 'mcp' and t.preset and t.preset == _preset(connection) for t in serving):  # fmt: skip
        return IS_TRACKER.format(name=connection.name)
    return ''


def not_available(workspace, tracker) -> str:
    """Why `tracker` cannot be picked for `workspace` when it has no connection to use."""
    if getattr(tracker, 'preset', '') and connection_scope.limited(
        workspace, public_config__preset=tracker.preset
    ):
        return TRACKER_LIMITED.format(name=tracker.name)
    return NOT_CONNECTED


def shown(user, connections, rows) -> list[dict]:
    """`rows` (the wire rows of `connections`, in order) as `user` is sent them: each says its
    `kind` and `access`, whether they `can_use` it and `can_manage_access` (never, for a kind
    that cannot be restricted); one they may not use keeps its name, kind and state and loses
    every other detail. `has_agents`: limited and given to an agent too, for one who may use it."""
    from .models import ConnectionGrant

    ok = connection_scope.usable_ids(user, [c.pk for c in connections])
    given = ConnectionGrant.objects.filter(connection_id__in=ok, agent__isnull=False)
    with_agents = set(given.values_list('connection_id', flat=True))
    from devtools.api.core_projects import admin_of

    admin = admin_of(user)
    out = []
    for c, row in zip(connections, rows, strict=True):
        of = kind(c)
        manages = bool(of) and connection_scope.may_manage_access(user, c, admin, ok)
        row = {**row, 'kind': of, 'access': c.access, 'can_use': c.pk in ok,
               'can_manage_access': manages,
               'has_agents': c.access == c.Access.RESTRICTED and c.pk in with_agents}  # fmt: skip
        if c.pk not in ok:
            public = row.get('public_config') or {}
            keep = [k for k in SHOWN_CLOSED if k in public and (k != 'hosted' or of == DATABASE)]
            row.update(public_config={k: public[k] for k in keep},
                       secret_keys=[], unreached=False)  # fmt: skip
        out.append(row)
    return out


def shown_one(user, connection, row) -> dict:
    return shown(user, [connection], [row])[0]
