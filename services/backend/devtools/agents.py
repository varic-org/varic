from __future__ import annotations

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from agents_core import routing
from agents_core import rules as agent_rules
from agents_core.login import check_model, harness_for
from core import background

from . import (
    agent_usage,
    agents_browser,
    agents_github,
    agents_inbox,
    agents_inbox_keys,
    agents_login,
    agents_place,
    agents_sources,
    execution,
    host_work,
    local_box,
)
from .models import (
    Agent,
    AgentEvent,
    AgentStep,
    AgentTurn,
    HostWork,
    WorkerHost,
    WorkspaceMembership,
)

TOOLS = frozenset(
    [
        'read',
        'ls',
        'grep',
        'find',
        'write',
        'edit',
        'bash',
        'powershell',
        'browser',
        'web',
        'issues',
    ]
)
EFFORTS = ('', 'off', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max')
LIMITS = {'name': 200, 'instructions': None, 'model': 200, 'provider': 60}
EDITABLE = ('name', 'instructions', 'model', 'provider', 'effort', 'tools', 'network', 'sandbox',
            'worktree', 'rules', 'proactive', 'proactive_tz', 'approvals', 'repos', 'sources')  # fmt: skip
IGNORED = ('project_id', 'workspace_id', 'box_id', 'workdir')
TURN_SETTINGS = ('model', 'effort', 'tools', 'worktree')
APPROVALS = ('ask', 'auto', 'all')
ACTIVE = ('queued', 'running')
Status = AgentTurn.Status
NO_BOX = (
    'The worker this agent runs on is offline or does not run agents. Connect one in Workers and let it '
    'run agents.'
)
FIXED_PROJECT = (
    'Where an agent works is fixed once it has run or something starts it. To move it, make a new '
    'agent there.'
)
NO_AGENT_HERE = "Varic's helper on this computer is not running: quit and reopen Varic."


class Conflict(ValueError):
    pass


def validate(data, *, partial=False) -> dict:
    if not isinstance(data, dict) or set(data) - {*EDITABLE, *IGNORED}:
        raise ValueError('Supply only supported agent fields.')
    if ('name' in data or not partial) and not str(data.get('name') or '').strip():
        raise ValueError('Give the agent a name.')
    for key, most in LIMITS.items():
        if not isinstance(data.get(key, ''), str):
            raise ValueError(f'The agent {key} must be a string.')
        if most and len(data.get(key, '')) > most:
            raise ValueError(f'The agent {key} can be at most {most} characters.')
    tools = data.get('tools', [])
    if not isinstance(tools, list) or any(t not in TOOLS for t in tools):
        raise ValueError('Select supported tools only.')
    if data.get('effort', '') not in EFFORTS:
        raise ValueError('Choose a supported effort level.')
    if 'approvals' in data and data['approvals'] not in APPROVALS:
        raise ValueError('Approvals are ask, auto or all.')
    for key in ('network', 'sandbox', 'worktree'):
        if key in data and not isinstance(data[key], bool):
            raise ValueError(f'The agent {key} setting is on or off.')
    if 'rules' in data:
        agent_rules.validate(data['rules'])
    if 'repos' in data:
        data = {**data, 'repos': agents_github.check_repos(data['repos'])}
    routing.check_proactive(data.get('proactive', ''), data.get('proactive_tz', ''))
    return {k: data[k] for k in EDITABLE if k in data}


def _iso(value):
    return value.isoformat() if value else None


def event_out(e: AgentEvent) -> dict:
    return {'id': e.id, 'text': e.text, 'source': e.source, 'created_at': _iso(e.created_at)}


def without_patches(found: dict) -> dict:
    """A saved step as a list shows it: a file's patch is read on its own (`workstream_chat`)."""
    files = [{k: v for k, v in f.items() if k != 'patch'} for f in found.get('files', [])]
    return {**found, 'files': files} if found else found


def turn_out(t: AgentTurn) -> dict:
    out = {'id': t.id, 'agent_id': t.agent_id, 'session': t.session, 'source': t.source,
           'prompt': t.prompt, 'status': t.status, 'waiting': t.waiting, 'final_text': t.final_text, 'error': t.error,
           'trigger_id': t.trigger_id, 'reply_to': t.reply_to or None, 'origin': t.origin, 'settings': t.settings,
           **({'by': t.sent_by.get_full_name() or t.sent_by.username} if t.source == 'trigger' and t.sent_by_id else {}), 'usage': t.usage, 'checkpoint': without_patches(t.checkpoint), 'started_at': _iso(t.started_at), 'ended_at': _iso(t.ended_at),
           'stopping': t.status == Status.RUNNING and t.work_id is not None and t.work.cancel_requested}  # fmt: skip
    if len(asked := agents_inbox.asked(t)) > 1:
        out['messages'] = [event_out(e) for e in asked]
    return out


def agent_out(a: Agent) -> dict:
    last = a.turns.select_related('work').order_by('-id').first()
    here = a.project_id is not None and local_box.runs_here(a.project)  # only a project has one
    folder = local_box.repo_path(a.project) if here else a.workdir if a.project_id is None else ''
    running = list(a.turns.filter(status=Status.RUNNING))
    return {'id': a.id, 'workspace_id': a.workspace_id, 'project_id': a.project_id,
            'box_id': a.box_id, 'workdir': folder,
            **{k: getattr(a, k) for k in EDITABLE}, 'session': a.session,
            'template': a.template, 'template_version': a.template_version,
            'created_at': _iso(a.created_at), 'updated_at': _iso(a.updated_at),
            'last_turn': turn_out(last) if last else None,
            'working': len(running), 'waiting': sum(t.waiting for t in running)}  # fmt: skip


def steps(turn: AgentTurn, after: int = 0) -> dict:
    rows = turn.steps.filter(seq__gt=after).order_by('seq')
    return {'turn_status': turn.status, 'steps': [
        {'id': s.id, 'turn_id': turn.id, 'seq': s.seq, 'kind': s.kind, 'name': s.name,
         'payload': s.payload, 'created_at': _iso(s.created_at)} for s in rows]}  # fmt: skip


def visible(user):
    """Every agent in a workspace `user` is an active member of, but none in a deleted project."""
    member = WorkspaceMembership.objects.filter(
        user=user, status=WorkspaceMembership.Status.ACTIVE
    ).values('workspace_id')
    return Agent.objects.filter(workspace_id__in=member, project__deleted_at__isnull=True)


def _taken(name) -> ValueError:
    return ValueError(
        f'This workspace already has an agent named "{name.strip()}". Pick another name.'
    )


def _unique_name(workspace, name, agent_id=None) -> None:
    taken = Agent.objects.filter(workspace=workspace, name__iexact=name.strip())
    if taken.exclude(pk=agent_id).exists():
        raise _taken(name)


def _runs_on(workspace, project, box_id):
    """The "Runs on" box: one of the workspace's, for an agent with no project (one in a
    project runs on the project's box). None = the workspace's default."""
    if box_id is None:
        return None
    if project is not None:
        raise ValueError("An agent that works on a project runs on the project's worker.")
    box = type(box_id) is int and WorkerHost.objects.filter(pk=box_id, workspace=workspace).first()
    if not box:
        raise ValueError('Pick a worker this workspace has.')
    return box


def _saved(agent: Agent, fields) -> Agent:
    agents_login.check_choice(agent, fields)
    try:
        with transaction.atomic():
            agent.save(update_fields=fields)
    except IntegrityError:
        raise _taken(agent.name) from None
    return agent


def create(user, workspace, data, *, project=None, **extra) -> Agent:
    fields = {**validate(data), **execution.workdir(project, data)}
    box = _runs_on(workspace, project, data.get('box_id'))
    _unique_name(workspace, fields['name'])
    if project is None:
        fields['worktree'] = False
    asked = {'sources': fields.pop('sources')} if 'sources' in fields else {}
    agent = Agent(workspace=workspace, project=project, box=box, created_by=user, **fields, **extra)
    if asked:  # checked against the default it starts with, never against itself
        agent.sources = agents_sources.validate(agent, asked['sources'], user)
    _saved(agent, None)
    agents_browser.enqueue(agent)
    return agent


def update(agent: Agent, data, by=None) -> Agent:
    fields = {**validate(data, partial=True), **execution.workdir(agent.project, data, agent)}
    if 'name' in fields:
        _unique_name(agent.workspace, fields['name'], agent.pk)
    if agent.project_id is None and 'worktree' in fields:
        fields['worktree'] = False
    browser_was_on = agents_browser.enabled(agent)
    moved = False
    if 'box_id' in data:
        fields['box'] = _runs_on(agent.workspace, agent.project, data['box_id'])
        moved = agent.project_id is None and getattr(fields['box'], 'pk', None) != agent.box_id
    if fields.get('sources', agent.sources) != agent.sources:
        fields['sources'] = agents_sources.validate(agent, fields['sources'], by)
    for key, value in fields.items():
        setattr(agent, key, value)
    if {'proactive', 'proactive_tz'} & fields.keys():
        was = Agent.objects.filter(pk=agent.pk).values_list('proactive', 'proactive_tz').first()
        if was != (agent.proactive, agent.proactive_tz):
            agent.proactive_at = timezone.now() if agent.proactive else None
            fields['proactive_at'] = agent.proactive_at
    _saved(agent, [*fields, 'updated_at'])
    if moved:  # a project agent's work follows project.box at claim time: never pinned
        _repin(agent)
    agents_browser.enqueue(agent, reinstall=not browser_was_on, retry_failed=True)
    return agent


def move_untouched(agent: Agent, project) -> Agent:
    """Another project (or none) for an agent nothing has used yet: no turn, no trigger. Its
    worker, model and sources belonged to the old place, so they start over there."""
    if agent.turns.exists() or agent.triggers.exists():
        raise ValueError(FIXED_PROJECT)
    fresh = {'project': project, 'box': None, 'provider': '', 'model': '', 'effort': '',
             'workdir': '', 'sources': Agent._meta.get_field('sources').get_default(),
             'worktree': agent.worktree and project is not None}  # fmt: skip
    for key, value in fresh.items():
        setattr(agent, key, value)
    agent.save(update_fields=[*fresh, 'updated_at'])
    return agent


def _repin(agent: Agent) -> None:
    """Its queued units (turns, and its jobs' checks) go where it runs now: its "Runs on" box,
    and with no project, no project's repo or token. Running ones finish where they are."""
    ctx = execution.of_agent(agent)
    jobs = list(agent.triggers.values_list('pk', flat=True))
    mine = Q(pk__in=agent.turns.values('work')) | Q(kind=HostWork.Kind.CHECK, params__job__in=jobs)
    moved = {'pinned_to': ctx.box}
    if ctx.project is None:
        moved.update(project=None, workspace=ctx.workspace)
    HostWork.objects.filter(mine, state=HostWork.State.QUEUED).update(**moved)


def leave_project(project, choice: str) -> None:
    """A project being deleted takes its agents with it ('delete'), or they stay in its
    workspace with no project ('detach'), their queued work with them -- moved off the project
    before its own work is stopped. Nothing moves while one of them is working."""
    live = [(agent, _live(agent)) for agent in project.agents.all()]
    if choice == 'detach':
        for agent, _ in live:
            agent.repos = agents_github.repos(agent)
            agent.project, agent.worktree = None, False
            # Its own workspace's team list, not the one the page shows.
            agent.sources = agents_sources.kept(agent)
            agent.save(update_fields=['project', 'worktree', 'repos', 'sources', 'updated_at'])
            _repin(agent)
        return
    for agent, turns in live:
        _drop(agent, turns)


def _live(agent: Agent) -> list:
    live = list(agent.turns.filter(status__in=ACTIVE).select_related('work'))
    if any(
        t.status == Status.RUNNING or (t.work and t.work.state != HostWork.State.QUEUED)
        for t in live
    ):
        raise Conflict(f'Stop the running turn before deleting the agent "{agent.name}".')
    return live


def _drop(agent: Agent, live) -> None:
    agent.events.filter(status=AgentEvent.Status.PENDING).update(status=AgentEvent.Status.CANCELLED)
    for t in sorted(live, key=lambda t: t.id, reverse=True):
        cancel(t)
    agent.delete()


def delete(agent: Agent) -> None:
    _drop(agent, _live(agent))


def _chat_settings(agent, session) -> dict:
    """What the chat picked for itself (`picked`); the rest follows the agent as it is now."""
    last = agent.turns.filter(session=session).exclude(origin='proactive').order_by('-id').first()
    picked = last.settings.get('picked') or () if last else ()
    return {k: last.settings[k] for k in picked if k in TURN_SETTINGS and k in last.settings}


def resolve(agent, overrides) -> dict:
    if not isinstance(overrides, dict) or set(overrides) - set(TURN_SETTINGS):
        raise ValueError('Turn settings are model, effort, tools and worktree only.')
    validate({**overrides, 'name': agent.name}, partial=True)
    settings = {k: overrides.get(k, getattr(agent, k)) for k in TURN_SETTINGS}
    if agent.project_id is None:
        settings['worktree'] = False  # no repo to branch: its scratch folder is its own
    # what differs from the agent: the chat's own pick, kept when the agent changes later
    settings['picked'] = [
        k for k in TURN_SETTINGS if k in overrides and overrides[k] != getattr(agent, k)
    ]
    return settings


def refusal(agent: Agent, settings: dict, unattended=False) -> Exception | None:
    """Why the agent cannot run now (no login, a model its harness cannot run, no box), or None.
    A box that is offline refuses a person only: an unattended run's work waits for the box."""
    ctx = execution.of_agent(agent)
    try:
        check_model(harness_for(agent.provider), settings['model'])
        if provider := agents_login.pick(ctx, agent.provider):
            # The agent's own model passed this at save; a chat's pick for one turn has not.
            if 'model' in settings.get('picked', ()):
                agents_login.check_gateway_id(provider, settings['model'])
        if why := agents_login.untested(ctx, provider, settings.get('model')):
            return ValueError(why)
        if not agents_login.for_box(ctx, agent.provider, model=agent.model or ''):
            whose = f'Project "{agent.project.name}"' if agent.project else f'Agent "{agent.name}"'
            return ValueError(agents_login.no_login(ctx, agent.provider, whose))
    except ValueError as exc:
        return exc
    if agents_place.no_box_at_all(ctx):
        return Conflict(agents_place.NO_BOX_YET)
    ws = ctx.workspace.id if ctx.workspace else None
    if not unattended and not host_work.live_host_exists(
        ctx.project, HostWork.Kind.AGENTS, ctx.box, ws
    ):
        return Conflict(NO_AGENT_HERE if ctx.runs_here else NO_BOX)
    return None


def new_chat(agent: Agent) -> int:
    """The next chat number. The caller holds the agent's row lock."""
    agent.session += 1
    agent.save(update_fields=['session', 'updated_at'])
    return agent.session


def waits(turn: AgentTurn) -> bool:
    """Whether a turn's run does not start at once: it waits for one of the box's agent slots
    (host_work.claim)."""
    if turn.work_id is None:
        return True
    units = HostWork.objects.filter(kind=HostWork.Kind.AGENTS).annotate(box=execution.ROUTED_BOX)
    box = units.filter(pk=turn.work_id).values_list('box', flat=True).first()
    busy = units.filter(host_id=box, state=HostWork.State.RUNNING).count()
    ahead = units.filter(box=box, state=HostWork.State.QUEUED, id__lt=turn.work_id)
    return busy + ahead.count() >= host_work.AGENT_SLOTS


def _dispatch(turn: AgentTurn) -> None:
    agents_browser.enqueue(turn.agent)
    turn.work = execution.enqueue(execution.of_agent(turn.agent), kind=HostWork.Kind.AGENTS,
                                  params={'turn_id': turn.id})  # fmt: skip
    turn.save(update_fields=['work'])


def settle(turn: AgentTurn, status, final='', error=None, usage=None) -> None:
    fields = dict(status=status, final_text=final, error=error, usage=usage or {}, live='',
                  ended_at=timezone.now())  # fmt: skip
    ran = AgentTurn.objects.filter(pk=turn.pk, status=Status.RUNNING).update(**fields)
    changed = ran or AgentTurn.objects.filter(pk=turn.pk, status=Status.QUEUED).update(**fields)
    settled = AgentTurn.objects.select_related('agent').filter(pk=turn.pk).first()
    if settled is None:
        return
    if not changed:
        return agent_usage.late(settled, usage)
    agent_usage.record(settled, bool(ran))
    if ran and status == Status.DONE:
        from . import agents_box

        agents_box.remember_model(settled)
    found = turn.origin == 'proactive' and status == Status.DONE and routing.proactive_quiet(final)
    if found and not _busy(settled.agent, turn.session):
        delete_chat(turn.agent, turn.session)
        return
    from . import agents_jobs, agents_review
    from .extension import agent as extension_agent

    if turn.source == agents_review.SOURCE:
        delete_chat(turn.agent, turn.session)
        return
    if turn.reply_to:
        from .tasks.agents import post_agent_reply

        transaction.on_commit(lambda: background.submit(post_agent_reply, turn.pk))
    agents_jobs.report(settled)
    agents_review.maybe(settled)
    extension_agent.settled(settled)
    agents_inbox.settled(settled)


def cancel(turn: AgentTurn) -> None:
    work = turn.work
    if turn.status == Status.QUEUED and (work is None or work.state == HostWork.State.QUEUED):
        if work is not None:
            host_work.finish(
                work, state=HostWork.State.FAILED, reason='Stopped.', error_kind='stopped'
            )
        settle(turn, Status.CANCELLED)
    elif turn.status == Status.RUNNING and work is not None:
        HostWork.objects.filter(pk=work.pk).update(cancel_requested=True)


def _in_chat(turn: AgentTurn, text, by, keep=('tz',), **run) -> AgentEvent:
    """A message from `by` to `turn`'s chat, run as `turn` was (model, effort, tools, approvals)."""
    settings = {k: v for k, v in turn.settings.items() if k in TURN_SETTINGS}
    return agents_inbox.post(AgentEvent.Source.APP, agent=turn.agent, session=turn.session, by=by,
                             text=text, settings=settings, payload={k: turn.settings[k] for k in keep if k in turn.settings},
                             approvals=turn.settings.get('approvals', ''), **run)  # fmt: skip


def retry(turn: AgentTurn, by=None) -> AgentEvent:
    if turn.status in ACTIVE:
        raise Conflict('That turn has not finished yet.')
    return _in_chat(turn, turn.prompt, by, keep=('tz', 'quiet'))


def steer(turn: AgentTurn, message: str, by=None) -> dict:
    """A Pi turn takes a steering message mid-turn; with the CLIs it is the chat's next message
    (`agents_inbox._folds`)."""
    e = _in_chat(turn, message, by, steer=turn.id)
    return {'steered': e.turn_id == turn.id, 'turn_id': e.turn_id, 'event_id': e.id}


def answer(user, aid: str, decision: str, always: bool) -> None:
    """The person's answer to a paused tool call, for its run's box; `always` makes it a rule.
    The event's key (the card) makes it the only answer."""
    if decision not in ('allow', 'deny'):
        raise ValueError('Answer allow or deny.')
    step = (AgentStep.objects.filter(kind='approval', payload__id=aid, turn__agent__in=visible(user))
            .select_related('turn__agent').first())  # fmt: skip
    if step is None:
        raise LookupError('That approval does not exist.')
    e = agents_inbox.post(AgentEvent.Source.APPROVAL, key=agents_inbox_keys.of(step.pk),
                          agent=step.turn.agent, session=step.turn.session, by=user,
                          payload={'id': aid, 'decision': decision, 'always': bool(always)})  # fmt: skip
    if e.duplicate or e.status == AgentEvent.Status.FAILED:
        raise Conflict(agents_inbox.ANSWERED)


def _save_always(step, decision) -> None:
    new = agent_rules.from_card(step.payload, decision)
    if not new:
        return
    agent = Agent.objects.select_for_update().get(pk=step.turn.agent_id)
    rules = [*new, *(agent.rules or [])]
    try:
        agent_rules.validate(rules)
    except ValueError:
        return
    agent.rules = rules
    agent.save(update_fields=['rules', 'updated_at'])


def _chat(agent, session):
    chat = agent.turns.filter(session=session)
    if not chat.exists():
        raise LookupError('That chat does not exist.')
    return chat


def rename(agent: Agent, session: int, title) -> dict:
    title = str(title or '').strip()
    if not title or len(title) > 200:
        raise ValueError('Give the chat a title of up to 200 characters.')
    _chat(agent, session)
    agent.titles = {**(agent.titles or {}), str(session): title}
    agent.save(update_fields=['titles', 'updated_at'])
    return {'session': session, 'title': title}


def _busy(agent: Agent, session: int) -> bool:
    return (agent.turns.filter(session=session, status__in=ACTIVE).exists()
            or agents_inbox.waiting(agent, session).exists())  # fmt: skip


def delete_chat(agent: Agent, session: int) -> None:
    chat = _chat(agent, session)
    if _busy(agent, session):
        raise Conflict('Stop the running task before deleting this chat.')
    agent.events.filter(session=session).delete()
    chat.delete()
    agent.titles = {k: v for k, v in (agent.titles or {}).items() if k != str(session)}
    agent.save(update_fields=['titles', 'updated_at'])
