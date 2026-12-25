"""Who may use a connection: read it, and set it.

A source or a database is open to every member of its workspace, or limited to chosen ones
(`Connection.access`, `ConnectionGrant`). An owner or admin of the workspace decides, and so
does the member who connected it while they may use it themselves; anyone else who can see
the row is told only whether they may use it. Every decision is
`devtools.connection_scope`'s; the routes only carry it.
"""

from django.db import transaction
from django.db.models import Q
from ninja.errors import HttpError

from devtools.api.core_projects import ADMIN_ROLES, admin_of
from devtools.connection_scope import manageable, may_manage_access, may_use
from devtools.models import Agent, WorkspaceMembership

from .api_workflow_ns import aw
from .api_workflow_schemas import ConnectionAccessIn, ConnectionAccessOut
from .connection_access import kind, refusal
from .models import Connection, ConnectionGrant

router = aw.router

NOT_YOURS = 'Only a workspace admin or the member who connected it can change who may use it.'
UNKNOWN_ACCESS = 'Access is "everyone" or "restricted".'
NOT_ACTIVE = '{names} {verb} not an active member of this workspace.'
NOT_HERE = '{n} of the people sent {verb} not in this workspace.'
AGENTS_NOT_HERE = '{n} of the agents sent {verb} not in this workspace.'
#: An id no row can carry is one nobody has: never sent to the database.
_NO_ID = 2**63
ACTIVE = WorkspaceMembership.Status.ACTIVE


def _seen(request, conn_id: int, lock=False) -> Connection:
    rows = manageable(request.user)
    rows = rows.select_for_update(of=('self',)) if lock else rows
    found = rows.filter(id=conn_id).first() if 0 < conn_id < _NO_ID else None
    if found is None:
        raise HttpError(404, 'Connection not found')
    return found


def _person(membership) -> dict:
    user = membership.user
    return {'user_id': user.id, 'username': user.username, 'email': user.email or ''}


def _out(user, connection) -> dict:
    manages = may_manage_access(user, connection)
    out = {'access': connection.access, 'can_use': may_use(user, connection),
           'can_manage_access': manages and bool(kind(connection))}  # fmt: skip
    if not manages:
        return out
    grants = connection.grants.filter(membership__isnull=False)
    grants = grants.select_related('membership__user').order_by('id')
    admins = WorkspaceMembership.objects.filter(
        workspace_id=connection.workspace_id, status=ACTIVE, role__in=ADMIN_ROLES
    )
    open_to_all = connection.access == Connection.Access.EVERYONE
    return {
        **out,
        'refusal': (refusal(connection) if open_to_all else '') or None,
        'members': [{**_person(g.membership), 'status': g.membership.status} for g in grants],
        'always': [
            {**_person(m), 'role': m.role} for m in admins.select_related('user').order_by('id')
        ],
        'agents': [
            {'agent_id': a.pk, 'name': a.name, 'project_id': a.project_id,
             'project_deleted': a.project_id is not None and a.project.deleted_at is not None}
            for a in Agent.objects.filter(connection_grants__connection=connection)
            .select_related('project').order_by('name', 'id')
        ],
    }  # fmt: skip


@router.get('/connections/{conn_id}/access/', response=ConnectionAccessOut)
def get_connection_access(request, conn_id: int):
    """Who may use it. The members it is given to, the admins who always may and why it
    cannot be restricted are sent only to someone who decides."""
    return _out(request.user, _seen(request, conn_id))


def _given(connection, user_ids) -> set:
    """The memberships `user_ids` name: active members of its workspace, and anyone already
    holding a grant on it (suspended since, they stay until left out). Anyone else is a 400."""
    members = WorkspaceMembership.objects.filter(workspace_id=connection.workspace_id)
    named = Q(status=ACTIVE) | Q(connection_grants__connection=connection)
    known = dict(members.filter(named).values_list('user_id', 'pk'))
    if missing := set(user_ids) - known.keys():
        raise HttpError(400, _not_members(members, missing))
    return {known[i] for i in user_ids}


def _agents_given(connection, agent_ids) -> set:
    """The agents `agent_ids` name: its workspace's, not in a deleted project, and any already
    holding it (their project deleted since, they stay until left out). Anyone else is a 400."""
    here = Agent.objects.filter(workspace_id=connection.workspace_id)
    # Held until commit, so an agent deleted meanwhile waits and then takes its grant with it.
    list(here.select_for_update().filter(pk__in=agent_ids).values_list('pk', flat=True))
    named = Q(project__isnull=True) | Q(project__deleted_at__isnull=True)
    named |= Q(connection_grants__connection=connection)
    known = set(here.filter(named).values_list('pk', flat=True))
    if missing := set(agent_ids) - known:
        n = len(missing)
        raise HttpError(400, AGENTS_NOT_HERE.format(n=n, verb='is' if n == 1 else 'are'))
    return set(agent_ids)


def _not_members(members, missing) -> str:
    """Who was refused: by name where they are of this workspace, by count where they are not."""
    here = dict(members.values_list('user_id', 'user__username'))
    names = sorted(here[i] for i in missing if i in here)
    said = []
    if names:
        listed = ', '.join(names[:10]) + (f' and {len(names) - 10} more' if len(names) > 10 else '')
        said.append(NOT_ACTIVE.format(names=listed, verb='is' if len(names) == 1 else 'are'))
    if n := len(missing) - len(names):
        said.append(NOT_HERE.format(n=n, verb='is' if n == 1 else 'are'))
    return ' '.join(said)


@router.put('/connections/{conn_id}/access/', response=ConnectionAccessOut)
def set_connection_access(request, conn_id: int, data: ConnectionAccessIn):
    """Open it to everyone or limit it, and name every member and agent it is given to: each set
    sent replaces the one before, and one not sent stays. Open to everyone, it keeps no grant. A
    member who limits a connection they are not an admin of keeps their own use of it."""
    with transaction.atomic():
        connection = _seen(request, conn_id, lock=True)
        user = request.user
        if not may_manage_access(user, connection):
            raise HttpError(403, NOT_YOURS)
        if data.access not in Connection.Access.values:
            raise HttpError(400, UNKNOWN_ACCESS)
        restricted = data.access == Connection.Access.RESTRICTED
        if restricted and connection.access != data.access and (why := refusal(connection)):
            raise HttpError(400, why)
        members = connection.grants.filter(membership__isnull=False)
        agents = connection.grants.filter(agent__isnull=False)
        keep = set(members.values_list('membership_id', flat=True))
        keep_agents = set(agents.values_list('agent_id', flat=True))
        if data.user_ids is not None:
            keep = _given(connection, data.user_ids)
        if data.agent_ids is not None:
            keep_agents = _agents_given(connection, data.agent_ids)
        if not restricted:
            keep, keep_agents = set(), set()
        elif connection.workspace_id not in admin_of(user):
            mine = WorkspaceMembership.objects.filter(
                workspace_id=connection.workspace_id, user=user, status=ACTIVE
            )
            keep |= set(mine.values_list('pk', flat=True))
        connection.access = data.access
        connection.save(update_fields=['access'])
        members.exclude(membership_id__in=keep).delete()
        agents.exclude(agent_id__in=keep_agents).delete()
        held = set(members.values_list('membership_id', flat=True))
        held_agents = set(agents.values_list('agent_id', flat=True))
        ConnectionGrant.objects.bulk_create(
            [ConnectionGrant(connection=connection, membership_id=pk, granted_by=user)
             for pk in sorted(keep - held)]
            + [ConnectionGrant(connection=connection, agent_id=pk, granted_by=user)
               for pk in sorted(keep_agents - held_agents)]
        )  # fmt: skip
    return _out(user, connection)
