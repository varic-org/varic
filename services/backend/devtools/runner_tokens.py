"""A project's runner token is the team's, so a person who read it does not keep it.

Whoever `api.owned_q` admits can read a project's token (`GET /runner-token/`): its owner and
the workspace's owners and admins. When one of them stops being one -- removed, suspended or
demoted -- every token they could have read is rotated. A box fetches the token per unit
(`api/host_work.py::work_runner_token`) and the desktop per runner start
(`api/local_host.py`), so the team's runners pick the new one up; a copy anyone kept is dead.
"""

from __future__ import annotations

from django.utils import timezone

from .models import BoxInstallToken, Project, RunnerToken, WorkspaceMembership
from .models.runs.runner_token import generate_runner_token

ADMIN_ROLES = (WorkspaceMembership.Role.OWNER, WorkspaceMembership.Role.ADMIN)


def rotate(projects) -> int:
    rotated = 0
    for pk in RunnerToken.objects.filter(project__in=projects).values_list('pk', flat=True):
        rotated += RunnerToken.objects.filter(pk=pk).update(token=generate_runner_token())
    return rotated


def reach(workspace_id, user_id, role):
    """The projects whose token this seat could read."""
    projects = Project.objects.filter(workspace_id=workspace_id)
    return projects if role in ADMIN_ROLES else projects.filter(owner_id=user_id)


def seat_lost(membership: WorkspaceMembership) -> int:
    """`membership` no longer reads what it did (it is going, suspended or demoted). A seat
    that was not ACTIVE (a request, an invitation, a suspension) never read anything."""
    if membership.status != WorkspaceMembership.Status.ACTIVE:
        return 0
    # An install command they copied enrolls nothing now (`boxes.enroll` checks the issuer too).
    BoxInstallToken.objects.filter(
        workspace_id=membership.workspace_id,
        created_by_id=membership.user_id,
        used_at__isnull=True,
        replaced_at__isnull=True,
    ).update(replaced_at=timezone.now(), sealed=None)
    return rotate(reach(membership.workspace_id, membership.user_id, membership.role))
