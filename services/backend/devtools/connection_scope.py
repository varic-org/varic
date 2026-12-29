"""Which integration connections (`agentbuilder.Connection`) a project, or a workspace with no
project, may use.

Integrations (GitHub, Slack, MCP sources, databases) are connected ONCE per workspace: a row
with `project` NULL serves every project in it and every project-less agent and chat, and any
active member manages it. A project's own rows moved there (agentbuilder 0023), so for an
integration there is no other rung and `first` reads none. A project still holds an AI
account of its own (`credresolve` writes and reads that rung), which is why `visible` keeps
the project's rows. Never another workspace's (CONTRACT.md D3)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.db.models import F, Q

from .credresolve.store import scope_q

if TYPE_CHECKING:
    from django.contrib.auth.models import User


def _model():
    from agentbuilder.models import Connection

    return Connection


def workspace_of(project=None, workspace=None):
    """The workspace whose rows serve."""
    return workspace if workspace is not None else getattr(project, 'workspace', None)


def visible_q(project=None, workspace=None) -> Q:
    """The project's own rows and its workspace's; with no project, the workspace's alone."""
    own = scope_q(project) if project is not None else Q(pk__in=[])
    return own | scope_q(None, workspace_of(project, workspace))


def visible(project=None, workspace=None):
    return _model().objects.filter(visible_q(project, workspace))


class _System:
    def __repr__(self):
        return 'connection_scope.SYSTEM'


#: The actor of a turn with no person behind it (Slack, a schedule, a webhook, an unattended
#: run). It uses every connection open to everyone and no restricted one.
SYSTEM = _System()


@dataclass(frozen=True)
class ThroughAgent:
    """Someone talking to an agent, or nobody (`user` None): what the person may use, and what
    the agent was given for everyone who talks to it."""

    agent_id: int
    user: User | None = None


def through(agent, user=None) -> ThroughAgent:
    if agent.pk is None:
        raise ValueError('An unsaved agent holds no connection.')
    return ThroughAgent(agent.pk, user)


def _person(actor):
    """The saved user behind `actor`; None for SYSTEM and for nobody signed in. Anything else
    is a caller's mistake, never a quiet "no access"."""
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import AnonymousUser

    if isinstance(actor, ThroughAgent):
        return _person(actor.user or SYSTEM)
    if actor is SYSTEM or isinstance(actor, AnonymousUser):
        return None
    if isinstance(actor, get_user_model()) and actor.pk is not None:
        return actor
    raise TypeError(f'A connection is used by a saved user or SYSTEM, not {actor!r}.')


def _access_q(actor) -> Q:
    """Who may use a row, whatever scope it is read in: open to everyone; or restricted, for an
    active owner or admin of its workspace, an active member of it holding a grant, and anyone
    talking to an agent of it holding one."""
    from agentbuilder.models import ConnectionGrant

    q = _person_q(_person(actor))
    if isinstance(actor, ThroughAgent):
        given = ConnectionGrant.objects.filter(
            agent_id=actor.agent_id, agent__workspace_id=F('connection__workspace_id')
        ).values('connection_id')
        q |= Q(pk__in=given)
    return q


def _person_q(person) -> Q:
    everyone = Q(access=_model().Access.EVERYONE)
    if person is None:
        return everyone
    from agentbuilder.models import ConnectionGrant

    from .api.core_projects import ADMIN_ROLES
    from .models import WorkspaceMembership

    mine = WorkspaceMembership.objects.filter(user=person, status=WorkspaceMembership.Status.ACTIVE)
    admin = mine.filter(role__in=ADMIN_ROLES).values('workspace_id')
    granted = ConnectionGrant.objects.filter(
        membership__isnull=False,
        membership__in=mine,
        membership__workspace_id=F('connection__workspace_id'),
    ).values('connection_id')
    return everyone | Q(workspace_id__in=admin) | Q(pk__in=granted)


def usable_q(actor, project=None, workspace=None) -> Q:
    """`visible_q` narrowed to what `actor` may USE (`_access_q`). Every consumer that hands a
    connection to a model or runs something through it reads here."""
    return visible_q(project, workspace) & _access_q(actor)


def usable(actor, project=None, workspace=None):
    return _model().objects.filter(usable_q(actor, project, workspace))


def may_use(actor, connection) -> bool:
    return usable(actor, connection.project, connection.workspace).filter(pk=connection.pk).exists()


def usable_ids(actor, ids) -> set:
    """Which of these rows `actor` may use, in one query."""
    return set(_model().objects.filter(_access_q(actor), pk__in=ids).values_list('pk', flat=True))


def blocked(actor, ids) -> set:
    """The ids among `ids` that still exist and `actor` may not use: why a stored result is
    not shown to them. A deleted connection hides nothing."""
    ids = {i for i in ids if type(i) is int}
    if not ids:
        return set()
    rows = _model().objects.filter(pk__in=ids).exclude(_access_q(actor))
    return set(rows.values_list('pk', flat=True))


def named(ids) -> dict:
    """`{id: name}` of these rows, in id order: how a hidden result says what it used."""
    rows = _model().objects.filter(pk__in=ids).order_by('id')
    return dict(rows.values_list('pk', 'name'))


def blocked_names(actor, ids) -> list:
    return list(named(blocked(actor, ids)).values())


def hidden_by(actor, results) -> dict:
    """`{result id: [connection names]}` for each stored result (an object with `id` and
    `used_sources`) that `actor` may not see. One query for them all; a result with no stamp
    shows."""
    results = [r for r in results if r is not None]
    closed = blocked(actor, {i for r in results for i in r.used_sources or ()})
    if not closed:
        return {}
    names = named(closed)
    out = {}
    for r in results:
        used = set(r.used_sources or ())
        if mine := [name for pk, name in names.items() if pk in used]:
            out[r.id] = mine
    return out


def withheld(actor, project=None, workspace=None):
    """The place's rows `actor` may NOT use."""
    limited = visible(project, workspace).filter(access=_model().Access.RESTRICTED)
    return limited.exclude(_access_q(actor))


def closed(actor, project=None, workspace=None) -> dict:
    """`{id: name}` of the place's rows `actor` may NOT use: what a save of theirs leaves as it
    was, and never adds."""
    return dict(withheld(actor, project, workspace).order_by('pk').values_list('pk', 'name'))


def first(project, integration, workspace=None, **filters):
    """THE connection for `integration` this project (or project-less agent or chat) acts
    with: its workspace's. Integrations have no project rung, and a workspace holds one GitHub
    and one Slack (R617, a constraint on `Connection`), so there is no row to pick between."""
    rows = _model().objects.filter(integration=integration, **filters)
    return rows.filter(scope_q(None, workspace_of(project, workspace))).first()


def manageable_q(user) -> Q:
    """Rows a person may change: a workspace's, for any active member of it; a project's own AI
    account, for its owner while still an active member of its workspace."""
    from .models import WorkspaceMembership

    member = WorkspaceMembership.objects.filter(
        user=user, status=WorkspaceMembership.Status.ACTIVE
    ).values('workspace_id')
    return Q(project__isnull=True, workspace_id__in=member) | Q(
        project__owner=user,
        project__deleted_at__isnull=True,
        project__workspace_id__in=member,
    )


def manageable(user):
    """The rows a person may see on the Integrations page and ask about."""
    return _model().objects.filter(manageable_q(user))


def changeable(user):
    """The rows a person may change, sign in, check or remove: theirs to manage
    (`manageable_q`) and theirs to use. A restricted row is not changed by someone it is
    closed to."""
    return _model().objects.filter(manageable_q(user) & _access_q(user))


def may_manage_access(user, connection, admin_ws=None, usable=None) -> bool:
    """Whether `user` decides who may use `connection`: an active owner or admin of its
    workspace, or the member who connected it for as long as they may use it themselves.
    `admin_ws`: `core_projects.admin_of(user)`, and `usable`: the ids `user` may use among the
    rows in hand (all of a workspace they are an active member of) -- each read once by a
    caller with many rows."""
    from .api.core_projects import admin_of

    if connection.workspace_id in (admin_of(user) if admin_ws is None else admin_ws):
        return True
    if connection.owner_id != user.id:
        return False
    if usable is None:
        return changeable(user).filter(pk=connection.pk).exists()
    return connection.pk in usable


def limited(workspace, **filters) -> bool:
    """Whether the workspace has a connection matching `filters` that is limited to chosen
    people: why a reader acting for everyone does not find it."""
    rows = visible(None, workspace).filter(access=_model().Access.RESTRICTED, **filters)
    return rows.exists()


def judged_address(public_config) -> tuple[str | None, str]:
    """`(refusal, note)` for a connection's address: a server dialling for its members never
    takes an internal one; the note is for plain http it accepted (R797 item 5). A secret is
    bound to its address, so a moved one takes it again."""
    from credentials_core import urlguard
    from credentials_core.sources import address

    from . import local_box

    url = address({'public_config': public_config})
    if not url:
        return None, ''
    why, found = urlguard.judge(url, private_ok=local_box.on_this_computer())
    if why == urlguard.UNRESOLVABLE:  # not up yet: the dial judges it again
        return None, ''
    return why, '' if why else urlguard.http_note(url, found)


def refused_address(public_config) -> str | None:
    return judged_address(public_config)[0]
