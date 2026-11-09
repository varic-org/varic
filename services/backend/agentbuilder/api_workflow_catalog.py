"""The server-driven palette — seed templates, the connector/tool registry — and
the Skill CRUD an agent step selects from.

Lifted verbatim out of `api_workflow.py` (2026-08-22 file-size paydown).

`router` IS api_workflow.py's router, read once at module scope through the late-bound
view — api_workflow.py binds it before it imports this module, and the decorators below
stay byte-identical because of it. Importing this module is what REGISTERS these routes;
api_workflow.py imports the route modules last, and that import order is the registration
order. Everything else api_workflow defines is read as `aw.<name>` — one address per
helper, never a by-value import, so a test that patches `agentbuilder.api_workflow.<name>`
reaches the real call site.
"""

from ninja.errors import HttpError

from devtools import this_computer

from .api_workflow_ns import aw
from .api_workflow_schemas import SkillIn, SkillRow, TemplateRow
from .default_skills import ensure_default_skills
from .graphs import db_triage_graph, pr_review_graph
from .integrations.registry import REGISTRY
from .models import Skill
from .schemas import RegistryOut

router = aw.router


# --- registry (server-driven palette) ----------------------------------------


@router.get('/templates/', response=list[TemplateRow])
def list_templates(request):
    """The seed graphs the builder offers — real graphs (the same ones the engine
    runs), so the canvas renders something meaningful before anything is saved."""
    pr_nodes, pr_edges = pr_review_graph()
    db_nodes, db_edges = db_triage_graph()
    return [
        {
            'key': 'pr_review',
            'name': 'PR review',
            'description': 'Read a PR diff → review it → propose comments → you approve.',
            'nodes': pr_nodes,
            'edges': pr_edges,
        },
        {
            'key': 'db_triage',
            'name': 'Stuck-job triage',
            'description': 'Find stuck jobs → propose a reset per row → you approve.',
            'nodes': db_nodes,
            'edges': db_edges,
        },
    ]


@router.get('/registry/', response=RegistryOut)
def get_registry(request):
    """The installed connectors' capabilities — drives the builder node palette.
    Unlike the legacy agent registry, this includes queries (Seam 3).

    Also carries the agent node's pre-fill models: the two run-time defaults, TIER tokens
    of the project default (`tier:cheap`, `tier:best`) that each run resolves against the
    AI the project selected — so the builder pre-fills with exactly what the engine runs,
    and names no vendor."""
    from . import tool_catalog
    from .run_builder import _AGENT_DEFAULT_MODEL, _AGENT_REVIEW_DEFAULT

    return RegistryOut(
        tools=tool_catalog.TOOLS,
        triggers=REGISTRY.offered_triggers(),
        sources=REGISTRY.offered_sources(),
        queries=REGISTRY.offered_queries(),
        actions=REGISTRY.offered_actions(),
        agent_default_model=_AGENT_DEFAULT_MODEL,
        agent_review_model=_AGENT_REVIEW_DEFAULT,
    )


# --- skills (reusable instruction sets, selected by agent nodes) --------------


def _skill_row(s: Skill) -> dict:
    return {
        'id': s.id,
        'name': s.name,
        'description': s.description,
        'body': s.body,
        'returns': s.returns or [],
    }


def _member_skills(user):
    from devtools.models import WorkspaceMembership

    member = WorkspaceMembership.objects.filter(
        user=user, status=WorkspaceMembership.Status.ACTIVE
    ).values('workspace_id')
    return Skill.objects.filter(this_computer.scope_q(), workspace_id__in=member)


def _owned_skill(request, skill_id: int) -> Skill:
    found = aw._member_skills(request.user).filter(id=skill_id).first()
    if found is None:
        raise HttpError(404, 'Skill not found')
    return found


def _skill_workspace(request, workspace_id: int | None, project_id: int | None):
    """Skills are the workspace's: named directly, through one of its projects, or the
    active one."""
    if project_id is not None:
        workspace = aw._get_project(request, project_id).workspace
        if workspace is None:
            raise HttpError(404, 'This project is in no workspace.')
        return workspace
    from devtools.api.projects import _active_workspace_or_403

    return _active_workspace_or_403(request, workspace_id)


@router.get('/skills/', response=list[SkillRow])
def list_skills(request, workspace_id: int | None = None, project_id: int | None = None):
    workspace = aw._skill_workspace(request, workspace_id, project_id)
    # Lazily materialize the default review skills once per workspace (same pattern as
    # ensure_default_workflows on the list view) — the seed command is manual, so
    # without this a new workspace shows "No skills yet" until someone remembers it.
    ensure_default_skills(workspace, request.user)
    return [
        aw._skill_row(s) for s in Skill.objects.filter(this_computer.scope_q(), workspace=workspace)
    ]


@router.post('/skills/', response=SkillRow)
def create_skill(request, data: SkillIn):
    workspace = aw._skill_workspace(request, data.workspace_id, data.project_id)
    s = Skill.objects.create(
        owner=request.user,
        workspace=workspace,
        name=data.name,
        description=data.description,
        body=data.body,
        returns=data.returns or [],
    )
    return aw._skill_row(s)


@router.put('/skills/{skill_id}/', response=SkillRow)
def update_skill(request, skill_id: int, data: SkillIn):
    s = aw._owned_skill(request, skill_id)
    s.name = data.name
    s.description = data.description
    s.body = data.body
    fields = ['name', 'description', 'body']
    # `None` means the payload never mentioned the shape — keep the stored one (R167).
    # `[]` sent deliberately still clears it, so a shape stays removable.
    if data.returns is not None:
        s.returns = list(data.returns)
        fields.append('returns')
    s.save(update_fields=fields)
    return aw._skill_row(s)


@router.delete('/skills/{skill_id}/', response={200: None})
def delete_skill(request, skill_id: int):
    deleted, _ = aw._member_skills(request.user).filter(id=skill_id).delete()
    if not deleted:
        raise HttpError(404, 'Skill not found')
    return 200, None
