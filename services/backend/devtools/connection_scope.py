"""Which integration connections (`agentbuilder.Connection`) a project, or a workspace with no
project, may use.

Integrations (GitHub, Slack, MCP sources, databases) are connected ONCE per workspace: a row
with `project` NULL serves every project in it and every project-less agent and chat, and any
active member manages it. A project's own rows moved there (agentbuilder 0023), so for an
integration there is no other rung and `first` reads none. A project still holds an AI
account of its own (`credresolve` writes and reads that rung), which is why `visible` keeps
the project's rows. Never another workspace's (CONTRACT.md D3)."""

from django.db.models import Q

from .credresolve.store import scope_q


def _model():
    from agentbuilder.models import Connection

    return Connection


def workspace_of(project=None, workspace=None):
    """The workspace whose rows serve; None for a project of another hosted workspace on this
    computer (`this_computer`): its work spends none of the active one's."""
    from . import this_computer

    if not this_computer.belongs(project):
        return None
    return workspace if workspace is not None else getattr(project, 'workspace', None)


def visible_q(project=None, workspace=None) -> Q:
    """The project's own rows and its workspace's; with no project, the workspace's alone."""
    own = scope_q(project) if project is not None else Q(pk__in=[])
    return own | scope_q(None, workspace_of(project, workspace))


def visible(project=None, workspace=None):
    return _model().objects.filter(visible_q(project, workspace))


def first(project, integration, workspace=None, **filters):
    """THE connection for `integration` this project (or project-less agent or chat) acts
    with: its workspace's. Integrations have no project rung, and a workspace holds one GitHub
    and one Slack (R617, a constraint on `Connection`), so there is no row to pick between."""
    rows = _model().objects.filter(integration=integration, **filters)
    return rows.filter(scope_q(None, workspace_of(project, workspace))).first()


def manageable_q(user) -> Q:
    """Rows a person may change: a workspace's, for any active member of it; a project's own AI
    account, for its owner while still an active member of its workspace."""
    from . import this_computer
    from .models import WorkspaceMembership

    member = WorkspaceMembership.objects.filter(
        user=user, status=WorkspaceMembership.Status.ACTIVE
    ).values('workspace_id')
    return Q(project__isnull=True, workspace_id__in=member) & this_computer.scope_q() | Q(
        project__owner=user,
        project__deleted_at__isnull=True,
        project__workspace_id__in=member,
    ) & this_computer.scope_q('project__')


def mode_of(project) -> str:
    """Where a connection is dialled from: the project's mode; with no project, wherever this
    backend runs."""
    from . import local_box

    if project is not None:
        return project.execution_mode
    return 'local' if local_box.on_this_computer() else 'cloud'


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
