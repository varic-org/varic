"""Workflow definition CRUD — what the canvas saves, and the server-side model
check every save must pass.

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

from devtools import vendor_route

from .api_workflow_ns import aw
from .models import WorkflowDefinition, WorkflowRun
from .schemas import WorkflowDefIn, WorkflowDefRow

router = aw.router


# --- workflow definitions (what the canvas saves) ----------------------------


def _validate_agent_models(nodes):
    """Reject a definition whose agent step names no model, naming the step.

    WHY here and not only in the builder: this is the real gate — the frontend check
    is a courtesy, and the API is reachable without it. Measured, not assumed: the
    shipped "Review PR" default carried cfg {'skills': '[]'} with no model at all, so
    every review fell to the cheap default and the same PR gave 0 findings one run and
    3 the next.

    THE SCOPE THAT MATTERS: this validates WRITING a definition. It is never applied
    to executing one — a saved workflow whose agent node has no model still runs and
    still resolves the same default it always did (run_builder._resolve_agent_model).
    Breaking someone's live PR-review workflow because a field became required later
    would be a worse bug than the one this closes."""
    for node in nodes:
        if node.type != 'agent':
            continue
        config = node.config or {}
        raw_cfg = config.get('cfg')
        cfg = raw_cfg if isinstance(raw_cfg, dict) else {}
        raw = cfg.get('model')
        model = '' if raw is None else str(raw).strip()
        if model:
            # A gateway namespace's id runs only where its provider is switched on for steps.
            if refusal := vendor_route.step_refusal(model):
                raise HttpError(400, refusal)
            continue
        label = str(config.get('label') or '').strip() or node.id
        raise HttpError(
            400, f"Pick a model for '{label}' — an agent step must name the model it runs on."
        )


@router.post('/definitions/', response=WorkflowDefRow)
def create_definition(request, data: WorkflowDefIn):
    project = aw._get_project(request, data.project_id)
    aw._validate_agent_models(data.nodes)
    d = WorkflowDefinition.objects.create(
        owner=project.owner,
        project=project,
        name=data.name,
        nodes=[n.dict() for n in data.nodes],
        edges=[e.dict() for e in data.edges],
        is_active=data.is_active,
    )
    return aw._def_row(d)


@router.get('/definitions/', response=list[WorkflowDefRow])
def list_definitions(request, project_id: int):
    project = aw._get_project(request, project_id)
    # Predefined system workflows materialize on first view. All four are ungated —
    # "varic in Slack" included, since 2026-09-02 — so every project lists every
    # default regardless of which integrations it has connected.
    from .default_workflows import ensure_default_workflows

    ensure_default_workflows(project)
    defs = list(WorkflowDefinition.objects.filter(project=project))
    # Latest run per definition, one query: order by (definition, -created_at) and keep
    # the first row seen for each definition_id. node_runs are prefetched for the summary.
    # The same single pass collects each definition's last ≤8 statuses (newest-first
    # here, reversed to oldest→newest on output) — no extra query.
    latest = {}
    recent = {}
    for r in (
        WorkflowRun.objects.filter(definition_id__in=[d.id for d in defs])
        .order_by('definition_id', '-created_at')
        .prefetch_related('node_runs')
    ):
        latest.setdefault(r.definition_id, r)
        statuses = recent.setdefault(r.definition_id, [])
        if len(statuses) < 8:
            statuses.append(r.status)
    out = []
    for d in defs:
        row = aw._def_row(d)
        r = latest.get(d.id)
        row['last_run'] = aw._last_run_summary(r) if r else None
        row['recent_statuses'] = list(reversed(recent.get(d.id, [])))
        out.append(row)
    return out


@router.get('/definitions/{def_id}/', response=WorkflowDefRow)
def get_definition(request, def_id: int):
    return aw._def_row(aw._owned_def(request, def_id))


@router.put('/definitions/{def_id}/', response=WorkflowDefRow)
def update_definition(request, def_id: int, data: WorkflowDefIn):
    d = aw._owned_def(request, def_id)
    aw._validate_agent_models(data.nodes)
    d.name = data.name
    d.nodes = [n.dict() for n in data.nodes]
    d.edges = [e.dict() for e in data.edges]
    d.is_active = data.is_active
    d.version = d.version + 1  # each save is a new version (provenance for in-flight runs)
    fields = ['name', 'nodes', 'edges', 'is_active', 'version']
    # A user editing a `default` workflow marks it customized so a future --resync
    # won't clobber their changes.
    if d.kind == WorkflowDefinition.Kind.DEFAULT and not d.customized:
        d.customized = True
        fields.append('customized')
    d.save(update_fields=fields)
    return aw._def_row(d)


@router.delete('/definitions/{def_id}/', response={200: None})
def delete_definition(request, def_id: int):
    d = WorkflowDefinition.objects.filter(
        aw._project_access_q(request.user, 'project__'),
        id=def_id,
    ).first()
    if not d:
        raise HttpError(404, 'Workflow not found')
    # Default (system-seeded) workflows — e.g. the Slack '@varic …' handler — are
    # protected: the UI hides delete for them, and this is the server-side backstop.
    if not d.deletable:
        raise HttpError(403, 'This is a default workflow and cannot be deleted.')
    d.delete()
    return 200, None
