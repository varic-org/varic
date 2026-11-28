from .. import agents, agents_github, agents_templates
from ..schemas import AgentFromTemplate
from .agents import _ctx, call, place, router


@router.get('/templates/')
def list_templates(request, project_id: int | None = None, workspace_id: int | None = None):
    """The templates, with what each lacks where the agent would run: the project, else the
    workspace (`workspace_id`, else the active one)."""
    return agents_templates.catalog(_ctx(request, project_id, workspace_id, None))


@router.get('/github-repos/')
def github_repos(request, project_id: int | None = None, workspace_id: int | None = None):
    """The repos an agent made here may pick: what its GitHub reaches -- the team's in the
    cloud, the person's own on this computer. {connected, repos: [{full_name, private}]}."""
    return call(agents_github.listed, _ctx(request, project_id, workspace_id, None))


@router.post('/from-template/', response={201: dict, 409: dict})
def from_template(request, data: AgentFromTemplate):
    workspace, project = place(request, data.project_id, data.workspace_id)
    try:
        made = call(agents_templates.create_from, request.user, workspace, data.key, data.inputs,
                    data.name, data.tz, project=project, provider=data.provider,
                    model=data.model, effort=data.effort, repos=data.repos)  # fmt: skip
    except agents_templates.Missing as exc:
        return 409, {'detail': str(exc), 'missing': exc.missing}
    triggers = [{**t.row, **({'url': t.url_once} if t.url_once else {})} for t in made.triggers]
    return 201, {'agent': agents.agent_out(made.agent), 'triggers': triggers}
