"""H3–H7 — a box claims a unit of work, says it is alive, and reports what happened.

`router` IS api.py's router, so these routes register on import; `api/__init__.py` imports
the split modules last and that import order is the route-registration order.

Everything that decides anything lives in `devtools/host_work.py`, not here: the sweeper is
a celery task that must refuse the identical things and must not need ninja to run. This
module is the door, and its job is to be thin enough that nothing can hide in it.

**No secret rides the claim.** The claim holds a per-deployment advisory lock, and the
repo's own rule is explicit — the credential blob is served out of band. H6 is that call:
one unit, one project, `Cache-Control: no-store`, derived from the WORK ROW rather than
from a parameter, so a box token is not a licence to read every project's key one id at a
time. H7 is the same shape for the one secret a ticket or scan runner needs: its project's
`RunnerToken`, for a unit the box HOLDS.
"""

from django.http import HttpResponse
from ninja import Body

from agents_core.rules import varic_name
from agents_core.varic_tools import SOURCE_TOOLS, read_input
from llm_core.providers.base import is_pass

from .. import api, execution, host_demand, host_work, host_work_kinds, setup_inbox, this_computer
from ..models import HostWork, ProjectSetupRecipe, RunnerToken
from ..schemas import (
    HostCredentialOut,
    HostRunnerTokenOut,
    NextWorkOut,
    WorkProgressIn,
    WorkProgressOut,
    WorkResultIn,
    WorkResultOut,
)
from .host import HOST_PROTOCOL_VERSION, InFlightHostAuth, WorkerHostAuth

router = api.router


def _held_or_409(request, work_id: int) -> HostWork:
    from ninja.errors import HttpError

    work = host_work.held_by(work_id, request.auth)
    if work is not None and getattr(request, 'box_token_rotated', False):
        # A replaced token finishes only what it started before the re-enroll.
        if work.claimed_at >= request.auth.rotated_at:
            work = None
    if work is None:
        # 409 and not 404: the unit usually EXISTS and has moved on -- reclaimed by the
        # sweeper, already answered, or never this box's. A box that lost its lease and came
        # back must not overwrite the answer that replaced it, and it needs to be able to
        # tell that from "no such id" in its own log.
        raise HttpError(409, 'This unit of work is no longer yours.')
    if not _act_for_owner(work):
        raise HttpError(409, ORPHANED)
    return work


#: A unit whose project, agent or turn is gone: no workspace to act for, so nothing to run.
ORPHANED = 'What this work was for no longer exists.'


def _act_for_owner(work) -> bool:
    """Read and spend as its owner's workspace, whichever one the page shows. A unit with no
    owner ends (False): acting for nobody would read the signed-out rows for a tagged
    workspace's work."""
    from ..agents_browser import PARAM

    if work.kind == HostWork.Kind.AGENTS and (work.params or {}).get(PARAM):
        return True  # worker-scoped image build, with no repo or workspace credentials
    owner = execution.owner_of(work)
    if owner is None:
        host_work.finish(work, state=HostWork.State.FAILED, reason=ORPHANED, error_kind='orphaned')
        return False
    this_computer.act_for(owner)
    return True


@router.get('/host/next-work/', response={200: NextWorkOut, 204: None}, auth=WorkerHostAuth())
def next_work(request, kinds: str = 'setup', protocol: int = 1, caps: str = ''):
    """Claim the oldest queued unit this box may serve -- or, for a protocol-2 box, a ticket
    or scan unit derived from its projects' state. 204 = nothing to do, and that is a
    perfectly ordinary answer on a 5-second poll. `caps`: what the box agent can do beyond
    its protocol (`projectless`: work with no project, `project_id` null)."""
    wanted = [k.strip() for k in kinds.split(',') if k.strip()]
    said = [c.strip() for c in caps.split(',') if c.strip()]
    work = host_work.claim(request.auth, wanted, protocol=protocol, caps=said)
    if work is None or not _act_for_owner(work):
        return 204, None
    project = work.project
    return 200, NextWorkOut(
        work_id=work.id,
        kind=work.kind,
        project_id=work.project_id,
        project_name=project.name if project else '',
        github_repo=(project.github_repo or '') if project else '',
        default_branch=_branch(project) if project else '',
        ref=work.ref,
        image=work.image,
        lease_seconds=host_work.LEASE_S,
        host_protocol=HOST_PROTOCOL_VERSION,
        lanes=host_demand.lanes_for(work.kind),
        exit_when_idle=work.kind in host_demand.LANES,
        max_concurrency=host_demand.MAX_CONCURRENCY,
        note=str((work.params or {}).get('note') or ''),
        approve=[str(a) for a in (work.params or {}).get('approve') or []],
        echo=bool((work.params or {}).get('echo')),
        digest=str((work.params or {}).get('digest') or ''),
        secrets=[str(n) for n in (work.params or {}).get('secrets') or []],
        kept=[str(n) for n in (work.params or {}).get('kept') or []],
        script=str((work.params or {}).get('script') or ''),
        autonomy=setup_inbox.autonomy(project) if work.kind == 'setup' else 'manual',
        repo_image=setup_inbox.repo_image(project) if work.kind == 'setup' and project else '',
        prior_runtimes=_prior_runtimes(project) if work.kind == 'setup' and project else {},
        **(_here(request.auth, project, secret=False) if project else {}),
    )


def _branch(project) -> str:
    """The branch this unit works on: learned from GitHub now when it never was, and '' when
    nobody knows -- the box then checks out the repository's own HEAD, never a guessed `main`."""
    from .. import branch_truth

    if not project.branch_from and project.github_repo:
        return branch_truth.learn(project)
    return branch_truth.known(project)


def _prior_runtimes(project) -> dict:
    """`{lang: version}` from the project's saved recipe's `plan.runtimes` (`{lang: {version,
    source}}`), {} when it has none."""
    row = ProjectSetupRecipe.objects.filter(project=project).only('plan').first()
    got = (row.plan or {}).get('runtimes') if row is not None else None
    if not isinstance(got, dict):
        return {}
    return {
        str(k): str(v['version'])
        for k, v in got.items()
        if isinstance(v, dict) and v.get('version')
    }


def _here(host, project, *, secret: bool) -> dict:
    """The fields only the box agent on this computer is sent, for a project that runs
    here: its folder and its own Claude credential, resolved now through the facade and
    kept nowhere. {} for every other box, so a server never learns a path or holds a token."""
    from .. import local_box

    if not (host.this_computer and local_box.runs_here(project) and project.box_id == host.id):
        return {}
    on_subscription = api._spends_subscription(project)
    out = {
        'repo_path': local_box.repo_path(project),
        'auth_mode': 'subscription' if on_subscription else 'api_key',
    }
    if secret:
        from .. import agents_chatgpt, setup_models
        from ..credresolve import anthropic_key_for, subscription_token_for

        chosen = setup_models.models_for(project)
        out['setup_model'] = chosen['model']
        if chosen['provider'] == 'anthropic':
            token = subscription_token_for(project) if on_subscription else None
            out['oauth_token'] = token or ''
            out['anthropic_key'] = '' if on_subscription else anthropic_key_for(project) or ''
        elif setup_models.is_server(chosen['provider']):
            # The project's own server, address and key: no proxy stands between two
            # processes on one machine.
            out['endpoint'] = setup_models.endpoint_for(project, with_address=True)
        elif chosen['provider'] == 'openai' and agents_chatgpt.spends(project):
            # The ChatGPT sign-in, and not the OpenAI key beside it (`runner_host`).
            out['codex_auth'] = agents_chatgpt.fresh(project)
        else:
            # The project's own key for the provider that writes its code, and no other:
            # a Claude credential that happens to be stored is not sent along.
            out['provider_keys'] = setup_models.key_for(project, chosen['provider'])
        key = out.get('anthropic_key') or next(iter(out.get('provider_keys', {}).values()), '')
        if is_pass(key):
            # The team pass works only at Varic's proxy: the CLI is pointed there.
            from ..credresolve import route_for

            out['llm_token'] = key
            out['llm_base_urls'] = {chosen['provider']: route_for(chosen['provider'], key)}
    return out


def _check_credential(work) -> HostCredentialOut:
    """GitHub for the job's agent, by the rule its `github` tool follows (`agents_github`):
    no repo, no token -- the check is member-written shell, and the workspace's GitHub reaches
    far more than this agent's repos. So on the Varic server, none either unless every repo
    the agent names is a project's of its workspace (`team_meant_for`)."""
    from .. import agents_github, execution
    from ..models import AgentTrigger

    job = AgentTrigger.objects.select_related('agent').filter(pk=(work.params or {}).get('job'))
    agent = job.first().agent if job.exists() else None
    if agent is None:
        ctx, repo = execution.of_work(work), getattr(work.project, 'github_repo', '') or ''
    else:
        names = agents_github.repos(agent)
        meant = agents_github.team_meant_for(agent, names)
        ctx, repo = execution.of_agent(agent), next(iter(names), '') if meant else ''
    return HostCredentialOut(
        project_id=work.project_id,
        github_token=agents_github.token(ctx) if repo else '',
        github_repo=repo,
    )


@router.get('/host/work/{work_id}/credential/', response=HostCredentialOut, auth=WorkerHostAuth())
def work_credential(request, work_id: int, response: HttpResponse):
    """The model credential for ONE claimed unit, out of band and never cached.

    D3: the project's own key, else its workspace's (`credresolve`). There is no box-wide or
    sibling-project fallback anywhere on this path -- a unit with neither is left queued by
    name at the claim. With the LLM proxy on (R435) the
    box gets a job token for Varic's `/llm/` instead, and the key never leaves Varic.
    """
    work = _held_or_409(request, work_id)
    response['Cache-Control'] = 'no-store'
    from ..cage.scrubbed_env import user_app_env
    from ..credresolve import github_token_for

    project = work.project
    if work.kind == HostWork.Kind.CHECK:  # a job's check script: GitHub for gh, and no more
        return _check_credential(work)
    if project is None:  # an agent's turn with no project: no repo to name, its login is H8's
        return HostCredentialOut(project_id=None)
    here = _here(request.auth, project, secret=True)
    if here:
        # No proxy and no GitHub token: the agent is a child of the app on the same
        # machine, and it clones nothing -- the code is the folder.
        return HostCredentialOut(
            project_id=project.id,
            default_branch=_branch(project),
            app_env=user_app_env(project),
            **here,
        )
    from .. import setup_models

    return HostCredentialOut(
        project_id=project.id,
        # The writer's vendor, by the rule a project on this computer follows too: a job
        # token for it through the proxy, or its own key with the proxy off.
        **setup_models.for_a_box(work, project),
        github_token=github_token_for(project) or '',
        github_repo=project.github_repo or '',
        default_branch=_branch(project),
        app_env=user_app_env(project),
    )


@router.get(
    '/host/work/{work_id}/runner-token/', response=HostRunnerTokenOut, auth=WorkerHostAuth()
)
def work_runner_token(request, work_id: int, response: HttpResponse):
    """H7: the project's runner token, for ONE held ticket or scan unit, never cached.

    Derived from the work row like H6, so a box token is not a way to collect every project's
    runner token one id at a time. A setup unit gets 409: it never runs the runner.
    """
    from ninja.errors import HttpError

    work = _held_or_409(request, work_id)
    if work.kind not in host_demand.LANES:
        raise HttpError(409, 'This unit of work does not run a runner.')
    from ..credresolve.facade import commit_author

    response['Cache-Control'] = 'no-store'
    token, _ = RunnerToken.objects.get_or_create(project=work.project)
    name, email = commit_author(work.project)
    return HostRunnerTokenOut(
        project_id=work.project_id, runner_token=token.token, git_name=name, git_email=email
    )


@router.get('/host/work/{work_id}/agent/', auth=WorkerHostAuth())
def work_agent_turn(request, work_id: int, response: HttpResponse):
    """H8: the agent turn a held `agents` unit runs -- the agent, the message, the chat so far,
    and the login its provider needs. Derived from the work row and never cached, like H6: the
    login is the PROJECT's key, and the box's model proxy keeps it out of the sandbox."""
    from ninja.errors import HttpError

    from .. import agents_box

    work = _held_or_409(request, work_id)
    if work.kind != HostWork.Kind.AGENTS:
        raise HttpError(409, 'This unit of work is not an agent turn.')
    response['Cache-Control'] = 'no-store'
    try:
        return agents_box.spec(work)
    except LookupError as exc:
        raise HttpError(409, str(exc)) from None


@router.post('/host/work/{work_id}/agent/tools/', auth=InFlightHostAuth())
def work_agent_tool(request, work_id: int, data: dict = Body(...)):
    """A call of one of Varic's own tools (Slack, GitHub, sources) from a held agent turn: {text} or
    {error}. Varic makes the call with its own token, which never reaches the box."""
    from .. import (
        agents_background,
        agents_box,
        agents_github,
        agents_jobs,
        agents_memory,
        agents_recall,
        agents_slack_tools,
        agents_sources,
        agents_sources_call,
    )

    work = _held_or_409(request, work_id)
    turn = agents_box.turn_of(work) if work.kind == HostWork.Kind.AGENTS else None
    try:
        if turn is None:
            raise ValueError('This turn is gone.')
        name = varic_name(str(data.get('tool') or ''))
        if turn.settings.get('review') and name not in agents_memory.TOOLS:
            raise ValueError('A memory review has the memory and skill tools only.')
        run = (agents_slack_tools.tool if name.startswith('slack_')
               else agents_jobs.tool if name == 'schedule_run'
               else agents_background.tool if name == 'run_in_background'
               else agents_recall.tool if name == 'search_chats'
               else agents_memory.tool if name in agents_memory.TOOLS
               else agents_sources.tool if name == 'sources'
               else agents_sources_call.run if name in SOURCE_TOOLS else agents_github.tool)  # fmt: skip
        given, refused = read_input(name, data.get('input') or {})
        if refused:
            raise ValueError(refused)
        result = run(turn, name, given)
        return result if isinstance(result, dict) else {'text': result}
    except ValueError as exc:
        return {'error': str(exc)}


@router.post('/host/work/{work_id}/agent/decide/', auth=InFlightHostAuth())
def work_agent_decide(request, work_id: int, data: dict = Body(...)):
    """Auto-approval for a held agent turn: {probability} that the tool call is routine, from the
    project's decision model, or {error}. The box sends the call already redacted."""
    from .. import decide

    work = _held_or_409(request, work_id)
    try:
        if work.kind != HostWork.Kind.AGENTS:
            raise ValueError('This unit of work is not an agent turn.')
        fields = {'context': decide.TOOL_CONTEXT, 'tool': str(data.get('tool') or ''),
                  'input': str(data.get('text') or '')[:4000]}  # fmt: skip
        return {'probability': decide.predicate(work.project, decide.ROUTINE, fields,
                                                workspace=work.workspace)}  # fmt: skip
    except ValueError as exc:
        return {'error': str(exc)}


@router.post('/host/work/{work_id}/progress/', response=WorkProgressOut, auth=InFlightHostAuth())
def work_progress(request, work_id: int, payload: WorkProgressIn):
    """The ONLY heartbeat. Every post extends the lease; a replayed seq is dropped.

    The floor of one post per ten seconds is not decoration: this repo has shipped a
    keepalive-less SSE pipe that hung for an hour, and a stall that looks like progress is
    the failure we keep paying for.
    """
    work = _held_or_409(request, work_id)
    fresh = payload.seq > work.frame_seq
    frames = payload.frames
    if work.kind == HostWork.Kind.SETUP:
        # Masked BEFORE anything keeps them: a value never lands in the frame tail raw.
        frames = setup_inbox.masked(work.project, frames, payload.secrets)
    work = host_work.progress(
        work, seq=payload.seq, frames=frames, phase=payload.phase, status=payload.status
    )
    out = WorkProgressOut(cancel=work.cancel_requested, lease_seconds=host_work.LEASE_S)
    if work.kind == HostWork.Kind.AGENTS:
        from .. import agents_box

        out.inbox = agents_box.on_progress(
            work, frames=frames, fresh=fresh, inbox_ack=payload.inbox_ack
        )
    if work.kind == HostWork.Kind.SETUP:
        # The conversation's half of the beat: the transcript from these frames, the person's
        # messages the box has not acked, and a mid-run verified result recorded.
        out.inbox, out.recorded = setup_inbox.on_progress(
            work,
            frames=frames,
            fresh=fresh,
            inbox_ack=payload.inbox_ack,
            checkpoint=payload.checkpoint,
            secrets=payload.secrets,
        )
    return out


@router.post('/host/work/{work_id}/result/', response=WorkResultOut, auth=InFlightHostAuth())
def work_result(request, work_id: int, payload: WorkResultIn):
    """Terminal, once. What a result MEANS belongs to its kind (`host_work_kinds`)."""
    work = _held_or_409(request, work_id)
    return host_work_kinds.handler(work.kind).on_result(work, payload)
