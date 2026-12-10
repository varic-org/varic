"""Project CRUD and the branch list.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from credentials_core import ANTHROPIC

from .. import api, box_move, boxes, branch_naming, branch_truth, decide, local_box, repo_branches
from ..credresolve import WRITABLE, has_github, write_secret
from ..model_catalog_gen import provider_for as _provider_for
from ..model_catalog_gen import provider_pin_error as _provider_pin_error
from ..models import (
    DevToolsHarness,
    HostWork,
    Project,
    ProjectCredential,
    ProjectRulebook,
    RunJob,
    WorkspaceMembership,
)
from ..schemas import BranchesOut, ProjectCreate, ProjectOut, ProjectPatch

router = api.router


@router.get('/branches/', response=BranchesOut)
def list_project_branches(request, project_id: int, refresh: bool = False):
    """FB-3: branches available as a stream target (create-stream picker). A project on this
    computer: the folder's local heads and origin's branches, read through the box transport.
    Otherwise the repo's branches via the GitHub API (credential-gated, cached 5 min;
    `refresh=true` bypasses the cache so the picker sees branches created since). The default
    branch is always first so the picker defaults to current behavior."""
    project = api.get_project_or_404(request, project_id)
    if local_box.runs_here(project):
        default = branch_truth.known(project) or local_box.detect_default_branch(project)
        names = local_box.branches(project)
    else:
        default = branch_truth.of(project)
        names = repo_branches.fetch(project, refresh=refresh).names
    ordered = ([default] if default else []) + [b for b in names if b != default]
    return BranchesOut(default_branch=default, branches=ordered)


def _active_workspace_or_403(request, explicit_id=None):
    """The workspace a write lands in.

    403, never 401. A 401 here would be read by the SPA's axios interceptor as an
    expired session — it hard-navigates to /login?reason=expired AND clears the
    sealed desktop session. A brand-new user with no workspace would be told their
    session expired and silently signed out of the desktop app.
    """
    qs = WorkspaceMembership.objects.filter(
        user=request.user,
        status=WorkspaceMembership.Status.ACTIVE,
    ).select_related('workspace')
    if explicit_id is not None:
        m = qs.filter(workspace_id=explicit_id).first()
        if m is None:
            raise HttpError(403, 'You are not a member of that workspace.')
        return m.workspace
    active_id = request.session.get('active_workspace_id')
    if active_id:
        m = qs.filter(workspace_id=active_id).first()
        if m is not None:
            return m.workspace
    m = api._implicit_membership(request.user)
    if m is None:
        raise HttpError(403, 'You are not in a workspace yet.')
    request.session['active_workspace_id'] = m.workspace_id
    return m.workspace


def _auto_create_workspace(request):
    """Twins-always (D3): a create with no workspace mints the caller's personal one
    instead of 403-ing — the desktop's twin registration must never be blocked on an
    onboarding flow the desktop user never sees. The minting itself is
    ensure_personal_workspace's; signup calls the same helper, so a project create and
    the front door cannot drift into two different personal workspaces.

    Late-bound import: workspaces.py is a route module too, and api/__init__.py's tail
    IS the route-registration order — a top-level import here would drag it forward."""
    from .workspaces import ensure_personal_workspace

    ws = ensure_personal_workspace(request.user)
    request.session['active_workspace_id'] = ws.id
    return ws


# ── Project CRUD ───────────────────────────────────────────────────────────────


def _check_provider_pin(pin: str) -> str:
    """Validate a provider pin against the catalog. '' = infer (always valid).
    Mirrors orchestrator web_projects._check_provider_pin: a pin no resolver reads must
    never be stored — resolution would silently ignore it and the project would quietly
    stay on credential inference while the user believes they pinned.

    Both mirrors ask the same generated function, rather than each holding its own list:
    a plane that disagreed with its twin about which pins are legal would accept a
    project setting the other refuses to serve."""
    pin = (pin or '').strip()
    refusal = _provider_pin_error(pin)
    if refusal:
        raise HttpError(400, refusal)
    return pin


@router.get('/projects/', response=list[ProjectOut])
def list_projects(request):
    from django.db.models import Exists, OuterRef

    from agentbuilder.models import Connection

    own = Connection.objects.filter(project=OuterRef('pk'), integration=ANTHROPIC)
    qs = (
        Project.objects.filter(Project.access_q(request.user))
        .select_related('harness', 'workspace', 'owner', 'credential')
        .annotate(own_anthropic=Exists(own))
        .prefetch_related('agents')
        .distinct()
        .order_by('-created_at')
    )
    admin_ws = api.admin_of(request.user)
    return [api._project_out(p, request.user, admin_ws) for p in qs]


def _runs_claude(harness, pin) -> bool:
    """Whether a project created with this AI runs any Claude model. No AI chosen runs
    nothing, Claude included: there is no default vendor."""
    if pin:
        return pin == 'anthropic'
    if harness is None:
        return False
    ids = [harness.worker_model, harness.review_model, *(harness.agent_models or {}).values()]
    return any(_provider_for(m) == 'anthropic' for m in ids)


@router.post('/projects/', response=ProjectOut)
def create_project(request, data: ProjectCreate):
    # A project is created INTO a workspace. _active_workspace_or_403 resolves the
    # caller's active one; when they are in none, EITHER plane mints their personal
    # one rather than 403-ing. The local/cloud split that used to live here went with
    # the signup pivot: every account owns a personal workspace from its first
    # request, so a workspace-less cloud create is now an account that predates the
    # pivot or an API caller, and both want the same answer the desktop gets. An
    # EXPLICIT workspace_id the caller is not in stays a 403 on every plane —
    # auto-create must never mask a permission refusal.
    try:
        workspace = _active_workspace_or_403(request, data.workspace_id)
    except HttpError:
        if data.workspace_id is not None:
            raise
        workspace = _auto_create_workspace(request)
    from .credentials import _refuse_refused_gateway_keys, refuse_github_token

    refuse_github_token(data)
    _refuse_refused_gateway_keys(data.provider_keys)
    if data.execution_mode not in Project.ExecutionMode.values:
        raise HttpError(400, f'Invalid execution_mode: {data.execution_mode}')
    if data.execution_mode == 'local' and not local_box.on_this_computer():
        raise HttpError(
            400, 'A local project lives on your computer: create it in the Varic desktop app.'
        )
    repo_path = local_box.repo_path_for(data)
    # THE HARNESS THE CALLER ASKED FOR, applied at create rather than accepted and ignored.
    # `ProjectCreate` has carried `harness_id` all along and nothing ever read it, so a
    # cloud project was always born with harness=NULL — and the claim-time fallback read
    # NULL as `claude` (since retired). The effect was a project that demanded an
    # ANTHROPIC key however the form was filled in: pick ChatGPT, paste a ChatGPT key, and
    # the run gate still refused you for a missing Anthropic credential.
    #
    # Same visibility rule as PATCH: a builtin, or one of this user's own customs, never
    # somebody else's. Validated BEFORE the transaction so an unknown id is a 400 rather
    # than a project left behind with the wrong AI.
    harness = None
    if data.harness_id:
        harness = DevToolsHarness.objects.filter(
            Q(is_builtin=True) | Q(owner=request.user),
            pk=data.harness_id,
        ).first()
        if harness is None:
            raise HttpError(400, f'Invalid harness_id: {data.harness_id}')

    cred = None
    with transaction.atomic():
        project = Project.objects.create(
            name=data.name,
            github_repo=data.github_repo,
            owner=request.user,
            workspace=workspace,
            harness=harness,
            rulebook_enabled=data.rulebook_enabled,
            setup_enabled=data.setup_enabled,
            provider_pin=_check_provider_pin(data.provider_pin),
            execution_mode=data.execution_mode,
            model_access=api._model_access_for(
                data.model_access,
                data.execution_mode,
                bool(repo_path),
                claude=_runs_claude(harness, data.provider_pin),
            ),
        )
        if project.model_access == Project.ModelAccess.SUBSCRIPTION:
            # `repo_path` is the folder about to be attached: the project will run here.
            api._refuse_subscription_elsewhere(project.execution_mode, bool(repo_path))
        # Codebase-rulebook M2: on → create the ProjectRulebook in 'pending'. The scan
        # is NOT fired here — it's credential-gated and fires from the post-commit
        # _maybe_enqueue_rulebook_scan once github_validated_at is set.
        if data.rulebook_enabled:
            ProjectRulebook.objects.create(project=project, scan_state='pending')
        if repo_path:
            local_box.attach(project, repo_path, (data.default_branch or '').strip()[:200])

        # The project's own AI account goes straight onto its `Connection` — the one record
        # every reader resolves (R291). GitHub was refused above: it is the workspace's.
        identities = [v for v in [str(getattr(data, WRITABLE[ANTHROPIC], None) or '').strip()] if v]
        for value in identities:
            write_secret(project, ANTHROPIC, value)
        # `ProjectCredential` carries what is NOT an identity: the app-env and the
        # non-Anthropic vendor keys. An identity-only create makes no row at all.
        if data.app_env or data.provider_keys:
            cred, _ = ProjectCredential.objects.get_or_create(project=project)
            if data.provider_keys:
                # Anthropic is skipped: it is an identity and was written onto its
                # connection above; accepting it here too would mean two places to look for
                # one credential.
                cred.extra_provider_keys = {
                    str(k).strip().lower(): str(v).strip()
                    for k, v in data.provider_keys.items()
                    if str(k).strip().lower() != 'anthropic' and str(v or '').strip()
                }
            if data.app_env:
                from ..cage.scrubbed_env import strip_env_quotes, user_env_rejection

                # Quote-normalized on EVERY write path (create + edit) — dotenv semantics.
                app_env = {str(k): strip_env_quotes(str(v)) for k, v in data.app_env.items()}
                for k in app_env:
                    reason = user_env_rejection(k)
                    if reason:
                        raise HttpError(422, f'Env var {k!r}: {reason}.')
                cred.app_env = app_env
            cred.save()

    # M0: validate AFTER the transaction commits — _revalidate_credential makes slow
    # external HTTP calls (GitHub + Anthropic, each bounded to 10s), so it must not run
    # inside the atomic block. Secrets are already persisted; validation only flags status,
    # it never rejects creation. Guarded so a validation error never propagates out of create.
    # Known M0 tradeoff: this adds up to ~20s of synchronous validation to the response;
    # M1 moves it to a background task (see TODO.md runner auto-provisioning epic).
    if identities or cred is not None:
        try:
            api._revalidate_credential(project)
        except Exception:
            api.logger.exception(
                'create_project: credential validation failed for project %s', project.id
            )

    _learn_branch(project, '' if repo_path else (data.default_branch or '').strip()[:200])
    api._maybe_enqueue_rulebook_scan(project)
    if project.execution_mode == Project.ExecutionMode.CLOUD:
        # A cloud project's work runs on its workspace's box; the first project mints it.
        # Guarded like the two above: a box is never a reason for create to fail.
        try:
            boxes.set_project_box(project, boxes.ensure_workspace_box(workspace))
        except Exception:
            api.logger.exception('create_project: no box for project %s', project.id)

    return api._project_out(project, request.user)


def _learn_branch(project, named: str) -> None:
    """The branch work runs on: the one the caller named (a pick, so confirmed), else the
    repository's own default from GitHub. Guarded: a branch is never a reason create fails."""
    try:
        if named:
            branch_truth.choose(project, named)
        elif project.github_repo and not project.branch_from:
            branch_truth.learn(project)
    except Exception:
        api.logger.exception('project %s: default branch not learned', project.id)


@router.get('/projects/{project_id}/', response=ProjectOut)
def get_project(request, project_id: int):
    project = api.get_project_or_404(request, project_id)
    return api._project_out(project, request.user)


def _columns(project) -> dict:
    return {f.attname: getattr(project, f.attname) for f in project._meta.concrete_fields}


@router.patch('/projects/{project_id}/', response=ProjectOut)
def patch_project(request, project_id: int, data: ProjectPatch):
    project = api.get_owned_project_or_404(request, project_id)
    before = _columns(project)
    repo_changed = False
    if data.name is not None:
        project.name = data.name
    if data.github_repo is not None and data.github_repo != project.github_repo:
        project.github_repo = data.github_repo
        repo_changed = True
    if repo_changed:
        # What was learned or confirmed was about the old repository: learn and ask again.
        project.branch_from, project.branch_confirmed_at = '', None
    if data.default_branch is not None and data.default_branch.strip():
        if data.default_branch != project.default_branch or project.branch_from != 'user':
            # Chosen in settings: a person's pick, confirmed (`branch_truth`).
            project.default_branch = data.default_branch.strip()[:200]
            project.branch_from, project.branch_confirmed_at = 'user', timezone.now()
    if data.intelligence_level is not None:
        if data.intelligence_level not in Project.IntelligenceLevel.values:
            raise HttpError(400, f'Invalid intelligence_level: {data.intelligence_level}')
        project.intelligence_level = data.intelligence_level
    if data.harness_id is not None:
        if data.harness_id == '':
            # '' = explicit unassign (the desktop orchestrator's ProjectPatch contract:
            # None means "not provided", '' clears back to the tier fallback).
            project.harness = None
        else:
            # Assignable = a builtin or one of the user's own customs (same visibility as
            # the harness list endpoint — never another user's harness).
            harness = DevToolsHarness.objects.filter(
                Q(is_builtin=True) | Q(owner=request.user),
                pk=data.harness_id,
            ).first()
            if harness is None:
                raise HttpError(400, f'Invalid harness_id: {data.harness_id}')
            project.harness = harness
    if data.ai_source is not None:
        if data.ai_source not in Project.AISource.values:
            raise HttpError(400, f'Invalid ai_source: {data.ai_source}')
        project.ai_source = data.ai_source
    if data.delivery_mode is not None:
        if data.delivery_mode not in Project.DeliveryMode.values:
            raise HttpError(400, f'Invalid delivery_mode: {data.delivery_mode}')
        project.delivery_mode = data.delivery_mode
    if data.review_identity is not None:
        if data.review_identity not in Project.ReviewIdentity.values:
            raise HttpError(400, f'Invalid review_identity: {data.review_identity}')
        project.review_identity = data.review_identity
    # FB-5 Phase 3. Validated by the SAME functions the orchestrator calls, so a template
    # one plane stores and the other refuses cannot exist (D4). '' clears back to the
    # built-in default — the reset gesture, and the rollback for the whole feature.
    # InvalidTemplateError carries the field name and is rendered as a field-scoped 422
    # by config/urls.py, so the message lands under the input that caused it.
    if data.branch_template is not None:
        project.branch_template = branch_naming.validate_branch_template(data.branch_template)
    if data.pr_title_template is not None:
        project.pr_title_template = branch_naming.validate_pr_title_template(data.pr_title_template)
    if data.provider_pin is not None:
        # '' = explicit clear back to credential inference (desktop contract).
        project.provider_pin = _check_provider_pin(data.provider_pin)
    if data.model_access is not None:
        api._set_model_access(project, data.model_access)
    if data.decision_model is not None:
        try:
            project.decision_model = decide.check(data.decision_model)
        except ValueError as exc:
            raise HttpError(400, str(exc)) from None
    rulebook_turned_on = False
    if data.rulebook_enabled is not None and data.rulebook_enabled != project.rulebook_enabled:
        project.rulebook_enabled = data.rulebook_enabled
        rulebook_turned_on = data.rulebook_enabled
    if data.setup_enabled is not None and data.setup_enabled != project.setup_enabled:
        project.setup_enabled = data.setup_enabled
    # ONLY what this request changed. A whole-row save writes back every column as it was
    # when this request read it, so a rename racing another PATCH reverted that one's
    # choice, and racing a ticket create it rewound `general_ticket_seq` -- the next ticket
    # then took an id that exists and failed on the unique constraint.
    changed = [name for name, value in before.items() if getattr(project, name) != value]
    if changed:
        project.save(update_fields=[*changed, 'updated_at'])
    # Codebase-rulebook M2: turning rulebook ON later creates the ProjectRulebook if
    # missing (pending) and fires the credential-gated scan trigger. Turning it OFF
    # leaves rows intact — the runner injects nothing via _fetch_rulebook's empty path —
    # so re-enabling restores prior rules. Never delete rules on toggle-off.
    if rulebook_turned_on:
        ProjectRulebook.objects.get_or_create(project=project, defaults={'scan_state': 'pending'})
        api._maybe_enqueue_rulebook_scan(project)
    # Twins-always (D4): a GitHub token validated against a BLANK repo has
    # github_valid=False (fine-grained PATs cannot be probed without a repo), and
    # nothing else re-runs validation — so the repo backfill must, or the widened
    # local claim gate refuses forever. Guarded like create: validation flags
    # status, it never fails the PATCH.
    if repo_changed:
        # Asked of the RESOLVER, not of a column: `cred is None or not github_token_enc`
        # skipped this entirely for a project whose token lives in an Integrations
        # connection — which is precisely the project the fine-grained-PAT problem below
        # strands, since nothing else re-runs validation.
        if has_github(project):
            try:
                api._revalidate_credential(project)
            except Exception:
                api.logger.exception(
                    'patch_project: credential validation failed for project %s', project.id
                )
    if repo_changed:
        _learn_branch(project, '')
        box_move.retry_copy(project)
    return api._project_out(project, request.user)


AGENT_CHOICES = ('delete', 'detach')


@router.delete('/projects/{project_id}/', response={204: None, 409: dict})
def delete_project(request, project_id: int, agents: str = ''):
    """`agents`: what happens to the agents that work on it -- deleted with it, or kept in the
    workspace with no project ('detach'). Asked (409, naming them) when it has any."""
    from .. import agents as agent_store

    project = api.get_owned_project_or_404(request, project_id)
    attached = list(project.agents.order_by('id').values('id', 'name'))
    if attached and agents not in AGENT_CHOICES:
        names = ', '.join(a['name'] for a in attached)
        return 409, {
            'detail': f'"{project.name}" has agents: {names}. Delete them with it, or keep '
            'them in the workspace without a project.',
            'agents': attached,
        }
    # SOFT delete (2026-08-13): mark the project deleted (it vanishes from every user-facing
    # surface immediately, via Project.access_q), ask its active box units to stop, and return
    # at once — nothing here waits on a box. The two-stage devtools.tasks.purge_deleted_projects
    # then revokes secrets once no unit is running and hard-deletes after the grace period.
    now = timezone.now()
    try:
        with transaction.atomic():
            # With the delete, not before it: a delete that fails keeps its agents.
            agent_store.leave_project(project, agents)
            project.deleted_at = now
            project.save(update_fields=['deleted_at'])
            # Release the project's site-origin claims WITH the delete: the origin unique
            # constraints cannot see deleted_at, so a kept
            # row squatted the globally-unique public origin for the whole purge grace
            # window — 409-blocking the successor claim (typically the SAME user's new
            # twin) with copy that blamed a foreign workspace. A claim is an
            # AUTHORIZATION slot, not recoverable data: releasing it here supersedes the
            # model's original keep-for-restore reasoning (restore has no UI, and a
            # restored project can re-claim in seconds; the claim route also reaps any
            # pre-fix stray whose holder is soft-deleted).
            released = project.site_origins.all().delete()[0]
            # Its code leaves every box that holds a copy; queued work for it will never run.
            box_move.purge_everywhere(project)
    except agent_store.Conflict as exc:
        return 409, {'detail': str(exc), 'agents': attached}
    if released:
        api.logger.info(
            '[devtools] project %s soft-deleted; released %s site origin claim(s)',
            project.id,
            released,
        )
    # Ticket runs on this computer or a runner box: asked to stop the same way a person does.
    RunJob.objects.filter(project=project, status=RunJob.Status.RUNNING).update(
        cancel_requested=True
    )
    stopping = HostWork.objects.filter(
        project=project, state__in=[HostWork.State.QUEUED, HostWork.State.RUNNING]
    ).update(cancel_requested=True)
    if stopping:
        api.logger.info(
            '[devtools] project %s soft-deleted; asked %s box unit(s) to stop',
            project.id,
            stopping,
        )
    return 204, None
