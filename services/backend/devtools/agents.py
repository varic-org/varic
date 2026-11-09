from __future__ import annotations

from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.utils import timezone

from agents_core import routing
from agents_core import rules as agent_rules
from agents_core.login import check_model, harness_for
from core import background

from . import (
    agent_usage,
    agents_github,
    agents_login,
    agents_place,
    execution,
    host_work,
    local_box,
    this_computer,
)
from .models import Agent, AgentStep, AgentTurn, HostWork, WorkerHost, WorkspaceMembership

TOOLS = frozenset(['read', 'ls', 'grep', 'find', 'write', 'edit', 'bash', 'powershell'])
EFFORTS = ('', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max')
LIMITS = {'name': 200, 'instructions': None, 'model': 200, 'provider': 60}
EDITABLE = ('name', 'instructions', 'model', 'provider', 'effort', 'tools', 'network', 'sandbox',
            'worktree', 'rules', 'proactive', 'approvals', 'repos')  # fmt: skip
IGNORED = ('project_id', 'workspace_id', 'box_id', 'workdir')
TURN_SETTINGS = ('model', 'effort', 'tools', 'worktree')
APPROVALS = ('ask', 'auto', 'all')
ACTIVE = ('queued', 'running')
Status = AgentTurn.Status
NO_BOX = (
    'The worker this agent runs on is offline or does not run agents. Connect one in Workers and let it '
    'run agents.'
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
    routing.check_proactive(data.get('proactive', 0))
    return {k: data[k] for k in EDITABLE if k in data}


def _iso(value):
    return value.isoformat() if value else None


def turn_out(t: AgentTurn) -> dict:
    return {'id': t.id, 'agent_id': t.agent_id, 'session': t.session, 'source': t.source,
            'prompt': t.prompt, 'status': t.status, 'final_text': t.final_text, 'error': t.error,
            'trigger_id': t.trigger_id, 'reply_to': t.reply_to or None, 'origin': t.origin, 'settings': t.settings,
            'usage': t.usage, 'started_at': _iso(t.started_at), 'ended_at': _iso(t.ended_at)}  # fmt: skip


def agent_out(a: Agent) -> dict:
    last = a.turns.order_by('-id').first()
    here = a.project_id is not None and local_box.runs_here(a.project)  # only a project has one
    folder = local_box.repo_path(a.project) if here else ''
    return {'id': a.id, 'workspace_id': a.workspace_id, 'project_id': a.project_id,
            'box_id': a.box_id, 'workdir': folder,
            **{k: getattr(a, k) for k in EDITABLE}, 'session': a.session,
            'template': a.template, 'template_version': a.template_version,
            'created_at': _iso(a.created_at), 'updated_at': _iso(a.updated_at),
            'last_turn': turn_out(last) if last else None,
            'working': a.turns.filter(status=Status.RUNNING).count()}  # fmt: skip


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
    return Agent.objects.filter(
        this_computer.scope_q(), workspace_id__in=member, project__deleted_at__isnull=True
    )


def _taken(name) -> ValueError:
    return ValueError(
        f'This workspace already has an agent named "{name.strip()}". Pick another name.'
    )


def _unique_name(workspace, name, agent_id=None) -> None:
    taken = Agent.objects.filter(workspace=workspace, name__iexact=name.strip())
    if this_computer.visible(taken).exclude(pk=agent_id).exists():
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
    fields = validate(data)
    box = _runs_on(workspace, project, data.get('box_id'))
    _unique_name(workspace, fields['name'])
    if project is None:
        fields['worktree'] = False
    agent = Agent(workspace=workspace, project=project, box=box, created_by=user, **fields, **extra)
    return _saved(agent, None)


def update(agent: Agent, data) -> Agent:
    fields = validate(data, partial=True)
    if 'name' in fields:
        _unique_name(agent.workspace, fields['name'], agent.pk)
    if agent.project_id is None and 'worktree' in fields:
        fields['worktree'] = False
    moved = False
    if 'box_id' in data:
        fields['box'] = _runs_on(agent.workspace, agent.project, data['box_id'])
        moved = agent.project_id is None and getattr(fields['box'], 'pk', None) != agent.box_id
    for key, value in fields.items():
        setattr(agent, key, value)
    if 'proactive' in fields:
        was = Agent.objects.filter(pk=agent.pk).values_list('proactive', flat=True).first()
        if not fields['proactive'] or not was:
            agent.proactive_at = timezone.now() if fields['proactive'] else None
            fields['proactive_at'] = agent.proactive_at
    _saved(agent, [*fields, 'updated_at'])
    if moved:  # a project agent's work follows project.box at claim time: never pinned
        _repin(agent)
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
            agent.project, agent.worktree = None, False
            agent.save(update_fields=['project', 'worktree', 'updated_at'])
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
    for t in sorted(live, key=lambda t: t.id, reverse=True):
        cancel(t)
    agent.delete()


def delete(agent: Agent) -> None:
    _drop(agent, _live(agent))


def _chat_settings(agent, session) -> dict:
    last = agent.turns.filter(session=session).exclude(origin='proactive').order_by('-id').first()
    return {k: v for k, v in last.settings.items() if k in TURN_SETTINGS} if last else {}


def resolve(agent, overrides) -> dict:
    if not isinstance(overrides, dict) or set(overrides) - set(TURN_SETTINGS):
        raise ValueError('Turn settings are model, effort, tools and worktree only.')
    validate({**overrides, 'name': agent.name}, partial=True)
    settings = {k: overrides.get(k, getattr(agent, k)) for k in TURN_SETTINGS}
    if agent.project_id is None:
        settings['worktree'] = False  # no repo to branch: its scratch folder is its own
    return settings


@this_computer.runs_as
def start_turn(agent: Agent, prompt, *, session=None, settings=None, source='ui', trigger=None,
               origin='', reply_to=None, approvals='', job=None, review=False,
               by=None) -> AgentTurn:  # fmt: skip
    """Continue chat `session`, or start a new chat when it is None. It waits behind the chat's
    running turn; otherwise it goes to the box now."""
    if agent.project is not None and agent.project.deleted_at:
        raise ValueError(f'Project "{agent.project.name}" was deleted.')
    if not isinstance(prompt, str) or not prompt.replace('\x00', '').strip():
        raise ValueError('Write a message first.')
    prompt = prompt.replace('\x00', '')
    if session is not None:
        if type(session) is not int:
            raise ValueError('A chat is a number.')
        _chat(agent, session)
    if settings is None:
        settings = _chat_settings(agent, session) if session is not None else {}
    settings = resolve(agent, settings)
    if approvals:
        settings['approvals'] = approvals
    if job:
        settings['job'] = job
    if review:
        settings['review'] = True
    if not reply_to and session is not None:
        began = agent.turns.filter(session=session, reply_to__has_key='channel').order_by('-id')
        if thread := began.values_list('reply_to', flat=True).first():
            settings['slack_thread'] = thread
    ctx = execution.of_agent(agent)
    if provider := agents_login.pick(ctx, agent.provider):
        check_model(harness_for(provider), settings['model'])
    if refusal := agents_login.untested(ctx, agent.provider, settings.get('model')):
        raise ValueError(refusal)
    if not agents_login.for_box(ctx, agent.provider, model=agent.model or ''):
        whose = f'Project "{agent.project.name}"' if agent.project else f'Agent "{agent.name}"'
        raise ValueError(f'{whose} has no {agent.provider or "model"} login. '
                         'Connect one in Settings → AI providers, or pick another provider.')  # fmt: skip
    ws = ctx.workspace.id if ctx.workspace else None
    nowhere = agents_place.no_box_at_all(ctx)
    if nowhere and source != 'trigger':
        raise Conflict(agents_place.NO_BOX_YET)
    if not nowhere and not host_work.live_host_exists(
        ctx.project, HostWork.Kind.AGENTS, ctx.box, ws
    ):
        raise Conflict(NO_AGENT_HERE if ctx.runs_here else NO_BOX)
    with transaction.atomic():
        agent = Agent.objects.select_for_update().get(pk=agent.pk)
        if session is None:
            agent.session += 1
            agent.save(update_fields=['session', 'updated_at'])
            session = agent.session
        busy = agent.turns.filter(session=session, status__in=ACTIVE).exists()
        turn = AgentTurn.objects.create(agent=agent, session=session, source=source, prompt=prompt,
                                        settings=settings, trigger=trigger, origin=origin,
                                        reply_to=reply_to or {}, sent_by=by)  # fmt: skip
        if nowhere:
            settle(turn, Status.FAILED, error=agents_place.NO_BOX_YET)
            turn.refresh_from_db()
        elif not busy:
            _dispatch(turn)
    return turn


def waits(turn: AgentTurn) -> bool:
    """Whether a new turn does not start at once: it waits behind its chat's running turn, or
    for one of the box's agent slots (host_work.claim)."""
    if turn.work_id is None:
        return True
    units = HostWork.objects.filter(kind=HostWork.Kind.AGENTS).annotate(box=execution.ROUTED_BOX)
    box = units.filter(pk=turn.work_id).values_list('box', flat=True).first()
    busy = units.filter(host_id=box, state=HostWork.State.RUNNING).count()
    ahead = units.filter(box=box, state=HostWork.State.QUEUED, id__lt=turn.work_id)
    return busy + ahead.count() >= host_work.AGENT_SLOTS


def _dispatch(turn: AgentTurn) -> None:
    turn.work = execution.enqueue(execution.of_agent(turn.agent), kind=HostWork.Kind.AGENTS,
                                  params={'turn_id': turn.id})  # fmt: skip
    turn.save(update_fields=['work'])


def next_in_chat(agent_id: int, session: int) -> None:
    """The chat's next waiting turn goes to the box, once nothing in it is running."""
    with transaction.atomic():
        Agent.objects.select_for_update().filter(pk=agent_id).first()
        chat = AgentTurn.objects.filter(agent_id=agent_id, session=session)
        if chat.filter(
            Q(status=Status.RUNNING) | Q(status=Status.QUEUED, work__isnull=False)
        ).exists():
            return
        waiting = chat.filter(status=Status.QUEUED, work__isnull=True).order_by('id').first()
        if waiting:
            _dispatch(waiting)


def settle(turn: AgentTurn, status, final='', error=None, usage=None) -> None:
    fields = dict(status=status, final_text=final, error=error, usage=usage or {}, live='',
                  ended_at=timezone.now())  # fmt: skip
    ran = AgentTurn.objects.filter(pk=turn.pk, status=Status.RUNNING).update(**fields)
    changed = ran or AgentTurn.objects.filter(pk=turn.pk, status=Status.QUEUED).update(**fields)
    settled = AgentTurn.objects.select_related('agent').filter(pk=turn.pk).first()
    if settled is None:
        return
    if changed:
        agent_usage.record(settled, bool(ran))
    if turn.origin == 'proactive' and status == Status.DONE and routing.found_nothing(final):
        delete_chat(turn.agent, turn.session)
        return
    from . import agents_review

    if turn.source == agents_review.SOURCE:
        delete_chat(turn.agent, turn.session)
        return
    if turn.reply_to:
        from .tasks.agents import post_agent_reply

        transaction.on_commit(lambda: background.submit(post_agent_reply, turn.pk))
    from . import agents_jobs

    agents_jobs.report(settled)
    agents_review.maybe(settled)
    next_in_chat(turn.agent_id, turn.session)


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


def retry(turn: AgentTurn) -> AgentTurn:
    if turn.status in ACTIVE:
        raise Conflict('That turn has not finished yet.')
    return _again(turn, turn.prompt)


def _again(turn: AgentTurn, prompt) -> AgentTurn:
    settings = {k: v for k, v in turn.settings.items() if k in TURN_SETTINGS}
    return start_turn(turn.agent, prompt, session=turn.session, settings=settings,
                      approvals=turn.settings.get('approvals', ''))  # fmt: skip


def _push(work: HostWork, item: dict) -> None:
    with transaction.atomic():
        work = HostWork.objects.select_for_update().get(pk=work.pk)
        items = list(work.inbox or [])
        n = max([i.get('id', 0) for i in items] + [work.inbox_acked]) + 1
        work.inbox = [*items, {**item, 'id': n}]
        work.save(update_fields=['inbox', 'updated_at'])


def steer(turn: AgentTurn, message: str) -> dict:
    """A Pi turn takes a steering message mid-turn; the CLIs get it as the next message."""
    provider = agents_login.pick(execution.of_agent(turn.agent), turn.agent.provider)
    running = turn.status == Status.RUNNING and turn.work is not None
    if running and provider and harness_for(provider) == 'pi' and str(message).strip():
        _push(turn.work, {'kind': 'steer', 'message': str(message)})
        return {'steered': True, 'turn_id': turn.id}
    queued = _again(turn, message)
    return {'steered': False, 'turn_id': queued.id}


def answer(user, aid: str, decision: str, always: bool) -> None:
    """The person's answer to a paused tool call, sent to the box; `always` makes it a rule."""
    if decision not in ('allow', 'deny'):
        raise ValueError('Answer allow or deny.')
    step = (AgentStep.objects.filter(kind='approval', payload__id=aid, turn__agent__in=visible(user))
            .select_related('turn__agent', 'turn__work').first())  # fmt: skip
    if step is None:
        raise LookupError('That approval does not exist.')
    answered = AgentStep.objects.filter(kind='approval_result', payload__id=aid).exists()
    if answered or step.turn.status != Status.RUNNING or step.turn.work is None:
        raise Conflict('That approval has already been answered.')
    with transaction.atomic():
        mine = AgentStep.objects.filter(pk=step.pk)
        payload = mine.select_for_update().values_list('payload', flat=True).get()
        if payload.get('answered'):
            raise Conflict('That approval has already been answered.')
        mine.update(payload={**payload, 'answered': True})
        _answer(step, aid, decision, always)


def _answer(step, aid, decision, always) -> None:
    if always:
        _save_always(step, decision)
    _push(step.turn.work, {'kind': 'approval', 'approval': aid, 'decision': decision,
                           'always': bool(always)})  # fmt: skip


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


def sessions(agent: Agent, q: str = '') -> list[dict]:
    turns = agent.turns.order_by('id').annotate(
        tools=Count('steps', filter=Q(steps__kind='tool_call'))
    )
    chats: dict = {}
    for t in turns:
        chats.setdefault(t.session, []).append(t)
    titles, needle, out = agent.titles or {}, q.strip().lower(), []
    for session, ts in chats.items():
        first, last, title = ts[0], ts[-1], titles.get(str(session), '')
        match = ''
        if needle:
            texts = (text for t in ts for text in (title, t.prompt, t.final_text))
            match = next((text for text in texts if needle in text.lower()), '')
            if not match:
                continue
        out.append({'session': session, 'title': title or first.prompt, 'turns': len(ts),
                    'source': first.source, 'origin': first.origin, 'trigger_id': first.trigger_id, 'status': last.status,
                    'steps': last.tools, 'answer': last.final_text, 'error': last.error,
                    'started_at': _iso(first.started_at),
                    'last_at': _iso(last.ended_at or last.started_at), 'match': match})  # fmt: skip
    return sorted(out, key=lambda c: c['last_at'], reverse=True)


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


def delete_chat(agent: Agent, session: int) -> None:
    chat = _chat(agent, session)
    if chat.filter(status__in=ACTIVE).exists():
        raise Conflict('Stop the running task before deleting this chat.')
    chat.delete()
    agent.titles = {k: v for k, v in (agent.titles or {}).items() if k != str(session)}
    agent.save(update_fields=['titles', 'updated_at'])
