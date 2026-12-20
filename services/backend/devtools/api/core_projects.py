"""Project/membership projections and the workspace admin gate.

Lifted verbatim out of `api.py`, which re-exports everything defined here. Shared
names are read as `api.<name>` - one address per helper, and never a by-value
import, so a test that patches it on `devtools.api` reaches the real call site.
"""

from django.utils import timezone
from ninja.errors import HttpError

from .. import branch_truth, decide, issue_keys, local_box
from ..credresolve import ai_source
from ..models import Agent, WorkspaceMembership
from ..schemas import ProjectOut, WorkspaceOut


def _email_verified(user) -> bool:
    ev = getattr(user, 'email_verification', None)
    # No row at all = an account created before verification existed. Treat as proved:
    # the alternative is telling every long-standing user to verify an address nobody
    # ever asked them about.
    return True if ev is None else ev.is_verified


def open_workspace(request, workspace_id: int) -> None:
    """Make `workspace_id` the session's active workspace, and remember it for the next session."""
    request.session['active_workspace_id'] = workspace_id
    WorkspaceMembership.objects.filter(user=request.user, workspace_id=workspace_id).update(
        last_active_at=timezone.now()
    )


def active_workspace(request):
    """The workspace the caller has open, or None when they are in none. Every list of a
    workspace's rows shows this one's alone, whichever kind it is."""
    qs = WorkspaceMembership.objects.filter(
        user=request.user, status=WorkspaceMembership.Status.ACTIVE
    ).select_related('workspace')
    active_id = request.session.get('active_workspace_id')
    m = (qs.filter(workspace_id=active_id).first() if active_id else None) or _implicit_membership(
        request.user
    )
    if m is None:
        return None
    request.session['active_workspace_id'] = m.workspace_id
    return m.workspace


def _implicit_membership(user):
    """The ACTIVE membership a session with no active workspace stands in: the one last opened
    (`open_workspace`); never opened, the workspace you
    were INVITED into, most recent first, else the first one joined -- never the oldest one
    you happen to be in (Decision 3). `invited_by` is written only by an accepted invite, so it
    is an exact discriminator. Both orderings carry workspace_id as a tiebreaker: order_by()
    REPLACES Meta.ordering, and same-timestamp rows (migration 0079's backfill) would otherwise
    resolve however the database returned them (R304). None when there is no such membership.
    The page and the desktop read the answer as `is_active` on `GET /workspaces/`."""
    qs = WorkspaceMembership.objects.filter(
        user=user, status=WorkspaceMembership.Status.ACTIVE
    ).select_related('workspace')
    return (
        qs.filter(last_active_at__isnull=False).order_by('-last_active_at', '-workspace_id').first()
        or qs.filter(invited_by__isnull=False).order_by('-created_at', '-workspace_id').first()
        or qs.order_by('created_at', 'workspace_id').first()
    )


def _membership_out(m, active_id=None) -> 'WorkspaceOut':
    """A list reads `active_members` as an annotation (`list_workspaces`); one row counts
    for itself."""
    count = getattr(m, 'active_members', None)
    if count is None:
        count = m.workspace.memberships.filter(status=WorkspaceMembership.Status.ACTIVE).count()
    return WorkspaceOut(
        id=m.workspace_id,
        name=m.workspace.name,
        slug=m.workspace.slug,
        role=m.role,
        status=m.status,
        member_count=count,
        discoverable=m.workspace.discoverable,
        is_active=(m.workspace_id == active_id),
        harness_id=m.workspace.harness_id,
        harness_name=(m.workspace.harness.name if m.workspace.harness_id else None),
    )


ADMIN_ROLES = (WorkspaceMembership.Role.OWNER, WorkspaceMembership.Role.ADMIN)


def admin_of(user) -> set:
    """The workspaces `user` is an ACTIVE owner or admin of, in one query."""
    return set(
        WorkspaceMembership.objects.filter(
            user=user, status=WorkspaceMembership.Status.ACTIVE, role__in=ADMIN_ROLES
        ).values_list('workspace_id', flat=True)
    )


def manages(project, user, admin_ws=None) -> bool:
    """`api.owned_q` for one project in hand: what the UI shows owner-only controls on.
    `admin_ws`: `admin_of(user)`, read once by a caller with many projects."""
    if project.owner_id == user.id:
        return True
    return project.workspace_id in (admin_of(user) if admin_ws is None else admin_ws)


def _workspace_admin_or_403(request, workspace_id: int):
    m = (
        WorkspaceMembership.objects.filter(
            workspace_id=workspace_id,
            user=request.user,
            status=WorkspaceMembership.Status.ACTIVE,
            role__in=ADMIN_ROLES,
        )
        .select_related('workspace')
        .first()
    )
    if m is None:
        raise HttpError(403, 'Only workspace admins can do that.')
    return m.workspace


def _project_out(project, user, admin_ws=None) -> ProjectOut:
    naming = issue_keys.naming(project)
    return ProjectOut(
        id=project.id,
        name=project.name,
        github_repo=project.github_repo,
        default_branch=branch_truth.known(project),
        intelligence_level=project.intelligence_level,
        harness_id=project.harness_id,
        harness_name=(project.harness.name if project.harness_id else None),
        rulebook_enabled=project.rulebook_enabled,
        setup_enabled=project.setup_enabled,
        reasoningbank_mode=project.reasoningbank_mode,
        delivery_mode=project.delivery_mode,
        review_identity=project.review_identity,
        branch_template=naming.branch_template,
        pr_title_template=naming.pr_title_template,
        commit_template=naming.commit_template,
        workspace_id=project.workspace_id,
        workspace_name=(project.workspace.name if project.workspace_id else None),
        runs_on=(project.workspace.runs_on if project.workspace_id else ''),
        is_owner=manages(project, user, admin_ws),
        provider_pin=project.provider_pin,
        decision_model=project.decision_model,
        decision_options=decide.OPTIONS,
        ai_source=ai_source(project),
        folder=local_box.repo_path(project) if local_box.runs_here(project) else '',
        model_access=project.model_access,
        agents=[a.name for a in sorted(project.agents.all(), key=lambda a: a.id)],
        card_agents=[
            a.name
            for a in sorted(project.agents.all(), key=lambda a: a.id)
            if a.template != Agent.GENERAL
        ],
        created_at=project.created_at.isoformat(),
        updated_at=project.updated_at.isoformat(),
    )
