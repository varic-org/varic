"""The one shared workspace fixture for agentbuilder tests (it replaces three verbatim copies).

Tests build Project rows directly, bypassing the API — the API is the only place that knows a
project lands in the caller's ACTIVE workspace — so without this the workspace-era
Project.access_q 404s every request (which is how test_api_workflow went red on main).

Gives the owner the same personal-workspace shape migration 0079 backfills. A user never passed
here gets no membership, so cross-user isolation assertions still hold.

Deliberately NOT named test*.py so unittest discovery does not treat it as a test module.
"""

from devtools.factories import builtin_harness
from devtools.models import Project, Workspace, WorkspaceMembership


def project_for(user, **kwargs):
    """Create a Project owned by `user` inside `user`'s personal workspace. Like
    `devtools.factories.mkproject`, it has chosen the Claude built-in unless the test names
    an AI (`harness=None`: none chosen) -- nothing runs on a vendor nobody selected (R577)."""
    if 'harness' not in kwargs and 'harness_id' not in kwargs:
        kwargs['harness'] = builtin_harness('claude')
    ws, _ = Workspace.objects.get_or_create(
        slug=f'ws-{user.id}', defaults={'name': f"{user.username}'s workspace", 'created_by': user}
    )
    WorkspaceMembership.objects.get_or_create(
        workspace=ws,
        user=user,
        defaults={
            'role': WorkspaceMembership.Role.OWNER,
            'status': WorkspaceMembership.Status.ACTIVE,
        },
    )
    return Project.objects.create(owner=user, workspace=ws, **kwargs)
