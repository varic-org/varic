"""Whose a harness is, and who may see and change it. A built-in is everyone's and read-only; a
private one is its owner's alone; a TEAM harness is its workspace's -- every active member sees
it, changes it and may make it the team's default (the rule the team's AI keys follow); a
private one is never the team's default, whoever asks.

Team harnesses live on the Varic server alone: the desktop profile makes none (`team_home`), so
there is never a second home; its work reads the team's default off the pass.
"""

from django.db.models import Q
from ninja.errors import HttpError

from .. import local_box
from ..models import DevToolsHarness, WorkspaceMembership

NOT_FOUND = 'Harness not found'
IS_DEFAULT = 'It is the team’s default — choose another first.'
PRIVATE = (
    'A harness of your own runs only your work. Make it a team harness to use it for everyone.'
)


def member_of(user, workspace_id) -> bool:
    return WorkspaceMembership.objects.filter(
        workspace_id=workspace_id, user=user, status=WorkspaceMembership.Status.ACTIVE
    ).exists()


def team_home(user, workspace_id):
    """The workspace id a new team harness is made in, for a member, on the Varic server.
    404 anywhere else: the desktop profile holds none, and a workspace is never probed."""
    if local_box.on_this_computer() or not member_of(user, workspace_id):
        raise HttpError(404, 'Not found')
    return workspace_id


def listed(user, workspace_id=None):
    """The built-ins and `user`'s own, plus -- asked for a workspace they are in -- its team's."""
    q = Q(is_builtin=True) | Q(owner=user)
    if workspace_id is not None and member_of(user, workspace_id):
        q |= Q(workspace_id=workspace_id)
    return DevToolsHarness.objects.filter(q)


def changeable(user, harness_id: str, workspace_id=None) -> DevToolsHarness:
    """The harness `user` may see by id: a built-in, their own, or a team harness of a workspace
    they are in -- of `workspace_id` alone when the change names one. 404 otherwise."""
    h = DevToolsHarness.objects.filter(pk=harness_id).first()
    if h is None:
        raise HttpError(404, NOT_FOUND)
    if h.workspace_id is None:
        mine = h.is_builtin or h.owner_id == user.id
    else:
        mine = workspace_id in (None, h.workspace_id) and member_of(user, h.workspace_id)
    if not mine:
        raise HttpError(404, NOT_FOUND)
    return h


def team_default(workspace, harness_id: str, user) -> DevToolsHarness:
    """The harness `workspace` may run everyone's work on: a built-in or one of its own team's.
    On the desktop profile the workspace row is this computer's alone -- the team's default is
    the Varic server's, read off the pass -- so the one person here may name their own."""
    allowed = Q(is_builtin=True) | Q(workspace=workspace)
    if local_box.on_this_computer():
        allowed |= Q(owner=user)
    h = DevToolsHarness.objects.filter(allowed, pk=harness_id).first()
    if h is not None:
        return h
    private = DevToolsHarness.objects.filter(pk=harness_id, owner__isnull=False).exists()
    raise HttpError(400, PRIVATE if private else f'Invalid harness_id: {harness_id}')


def refuse_default(h) -> None:
    """A team harness that is its workspace's default is not deleted from under the team."""
    if h.workspace_id is not None and h.workspace.harness_id == h.pk:
        raise HttpError(409, IS_DEFAULT)
