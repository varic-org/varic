from __future__ import annotations

import logging
import time

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from agents_core import routing
from agents_core import triggers as shared

from . import agents, this_computer
from .models import AgentTrigger, AgentTurn

log = logging.getLogger('varic.devtools')

KINDS = ('schedule', 'webhook', 'mention', 'match', 'router', 'watch')
SLACK = ('mention', 'match', 'router', 'watch')
WAIT_S = 120


def validate(data, *, partial=False) -> None:
    if not isinstance(data, dict) or set(data) - {'agent_id', 'kind', 'config', 'enabled'}:
        raise ValueError('Supply only agent_id, kind, config and enabled.')
    kind = data.get('kind')
    if (not partial or 'kind' in data) and kind not in KINDS:
        raise ValueError(f'The kind must be one of {", ".join(KINDS)}.')
    if (not partial or 'agent_id' in data) and type(data.get('agent_id')) is not int:
        raise ValueError('Choose an agent.')
    if not isinstance(data.get('config', {}), dict):
        raise ValueError('The config must be an object.')
    if 'enabled' in data and not isinstance(data['enabled'], bool):
        raise ValueError('A trigger is on or off.')
    if partial and 'config' not in data:
        return
    config = data.get('config', {})
    if 'token_hash' in config and kind != 'webhook':
        raise ValueError('Only a webhook has a URL token.')
    shared.check(kind, config)
    if kind in SLACK and not config.get('channel_id'):
        raise ValueError('Pick a Slack channel.')
    if kind == 'router':
        shared.check_routes(config)


def _routes_ok(user, agent, config) -> None:
    ids = {r['agent_id'] for r in config.get('routes') or []}
    same = agents.visible(user).filter(pk__in=ids, workspace_id=agent.workspace_id)
    if ids and same.count() != len(ids):
        raise ValueError('Each route must go to an agent in the same workspace.')


def _next(t: AgentTrigger):
    if t.kind != 'schedule' or not t.enabled:
        return None
    return shared.next_fire(t.config, timezone.now())


# Only the server writes these: a job's check script and after_job are set by the agent tool, which
# reviews the script and scopes the job to the agent.
INTERNAL = (
    'token_hash',
    'session',
    'reply_to',
    'chat',
    'check',
    'check_state',
    'after_job',
    'notes',
)


def hook_url(t: AgentTrigger, token: str) -> str:
    """Hosted: the public URL. Desktop: the app's own fixed loopback listener."""
    base = settings.PUBLIC_APP_URL
    if settings.BOX_RPC_TRANSPORT == 'inproc':
        from . import agents_hooks

        base = agents_hooks.base_url()
    return f'{base}/api/agents/hooks/{t.id}/{token}/'


def out(t: AgentTrigger, token: str = '') -> dict:
    iso = lambda v: v.isoformat() if v else None
    config = {k: v for k, v in t.config.items() if k != 'token_hash'}
    row = {'id': t.id, 'agent_id': t.agent_id, 'agent_name': t.agent.name, 'kind': t.kind,
           'config': config, 'enabled': t.enabled, 'last_fired_at': iso(t.last_fired_at),
           'next_fire_at': iso(t.next_fire_at), 'created_at': iso(t.created_at)}  # fmt: skip
    return {**row, 'url': hook_url(t, token)} if token else row


def visible(user):
    return AgentTrigger.objects.filter(agent__in=agents.visible(user)).select_related('agent')


def _visible_agent(user, agent_id):
    agent = agents.visible(user).filter(pk=agent_id).first()
    if agent is None:
        raise LookupError('The requested agent does not exist.')
    return agent


def create(user, data) -> dict:
    validate(data)
    agent = _visible_agent(user, data['agent_id'])
    if data['kind'] == 'router':
        _routes_ok(user, agent, data['config'])
    config = {k: v for k, v in data.get('config', {}).items() if k not in INTERNAL}
    token = ''
    if data['kind'] == 'webhook':
        token, config['token_hash'] = shared.new_token()
    t = AgentTrigger(
        agent=agent, kind=data['kind'], config=config, enabled=data.get('enabled', True)
    )
    t.next_fire_at = _next(t)
    t.save()
    return out(t, token)


def update(t: AgentTrigger, data, user) -> dict:
    if data.get('kind', t.kind) != t.kind:
        raise ValueError("A trigger's kind cannot change: make a new trigger.")
    validate({**data, 'kind': t.kind}, partial=True)
    if data.get('agent_id', t.agent_id) != t.agent_id:
        agent = _visible_agent(user, data['agent_id'])
        if agent.workspace_id != t.agent.workspace_id:
            raise ValueError("A trigger's agent must be in the same workspace.")
        t.agent = agent
    if t.kind == 'router' and 'config' in data:
        _routes_ok(user, t.agent, data['config'])
    if 'config' in data:
        keep = {k: t.config[k] for k in INTERNAL if k in t.config}
        config = {k: v for k, v in data['config'].items() if k not in INTERNAL}
        if 'only' in t.config:  # the trigger form neither shows nor sends a template's filter
            config.setdefault('only', t.config['only'])
        t.config = {**config, **keep}
    t.kind, t.enabled = data.get('kind', t.kind), data.get('enabled', t.enabled)
    t.next_fire_at = _next(t)
    t.save()
    return out(t)


def new_url(t: AgentTrigger) -> dict:
    """A fresh URL for a webhook; the old one stops working."""
    if t.kind != 'webhook':
        raise ValueError('Only a webhook has a URL.')
    token, t.config['token_hash'] = shared.new_token()
    t.save(update_fields=['config'])
    return {'url': hook_url(t, token)}


def fire(t: AgentTrigger, prompt: str = '', origin: str = '', *, agent=None, reply_to=None,
         session=None) -> AgentTurn:  # fmt: skip
    """The trigger's agent (or the one a router picked), in a new chat or continuing `session`. A
    schedule set to continue goes on in the chat its last run used, while that chat exists.
    It runs for its agent's workspace, whichever one is viewed (`this_computer`)."""
    agent = agent or t.agent
    with this_computer.running(agent):
        AgentTrigger.objects.filter(pk=t.pk).update(last_fired_at=timezone.now())
        from . import agents_jobs

        if agents_jobs.is_job(t) and not prompt:
            return _run_job(t, agent)
        if session is None and t.kind == 'schedule' and t.config.get('continue'):
            last = AgentTurn.objects.filter(trigger=t, agent=agent).order_by('-id').first()
            session = last.session if last else None
        text = prompt or t.config.get('prompt') or 'Do your job.'
        origin = (origin or shared.describe(t.kind, t.config))[: shared.MAX_ORIGIN]
        return agents.start_turn(agent, text, session=session, source='trigger', trigger=t,
                                 origin=origin, reply_to=reply_to, approvals=t.config.get('approvals', ''))  # fmt: skip


def _run_job(t: AgentTrigger, agent, out=None) -> AgentTurn | None:
    with this_computer.running(agent):
        return _job_turn(t, agent, out)


def _job_turn(t: AgentTrigger, agent, out) -> AgentTurn | None:
    from . import agents_jobs

    text = agents_jobs.run_prompt(t, out)
    if text is None:
        return None
    chat = t.config.get('chat')
    if chat is not None and not agent.turns.filter(session=chat).exists():
        chat = None
    turn = agents.start_turn(agent, text, session=chat, source='trigger', trigger=t,
                             origin=f'Job {t.id} · {shared.describe(t.kind, t.config)}'[: shared.MAX_ORIGIN],
                             reply_to=t.config.get('reply_to') or None, approvals=t.config.get('approvals', ''),
                             job={'id': t.id, 'report_to': t.config['session'], 'quiet': bool(t.config.get('quiet')),
                                  'once': 'at' in t.config, 'what': shared.describe(t.kind, t.config)})  # fmt: skip
    if chat is None:
        t.config = {**t.config, 'chat': turn.session}
        AgentTrigger.objects.filter(pk=t.pk).update(config=t.config)
    return turn


def fires(user, limit: int = 20) -> list[dict]:
    """Trigger turns, newest first; one whose trigger was deleted stays, with no kind."""
    turns = (AgentTurn.objects.filter(agent__in=agents.visible(user), source='trigger')
             .exclude(origin='proactive').select_related('agent', 'trigger')
             .order_by('-id')[:limit])  # fmt: skip
    return [{'turn_id': t.id, 'trigger_id': t.trigger_id, 'agent_id': t.agent_id,
             'agent_name': t.agent.name, 'kind': t.trigger and t.trigger.kind, 'origin': t.origin,
             'status': t.status, 'started_at': t.started_at.isoformat(),
             'ended_at': t.ended_at.isoformat() if t.ended_at else None} for t in turns]  # fmt: skip


def tick() -> int:
    """Fire every enabled schedule whose time has come, then set its next time. A schedule
    missed while beat was down fires once, not once per missed slot. Returns how many fired."""
    fired = 0
    due = AgentTrigger.objects.filter(
        this_computer.runs_q('agent__'),  # every signed-in workspace's, not the viewed one's alone
        kind='schedule',
        enabled=True,
        next_fire_at__lte=timezone.now(),
        agent__project__deleted_at__isnull=True,
    )
    for t in due.select_related('agent__project'):
        with transaction.atomic():
            if not AgentTrigger.objects.filter(pk=t.pk, next_fire_at=t.next_fire_at).update(
                next_fire_at=_next(t)
            ):
                continue
        turn = None
        try:
            turn = fire(t)
            fired += turn is not None
        except Exception as exc:
            log.warning('agent trigger %s could not start: %s', t.id, exc)
        if 'at' in t.config:
            t.delete() if turn is None else AgentTrigger.objects.filter(pk=t.pk).update(
                enabled=False
            )
    from . import agents_memory

    return fired + proactive() + agents_memory.tidy_due()


def proactive() -> int:
    """Agents due a proactive check: idle, and their interval since the last one has passed.
    Read-only tools; a run with nothing to raise leaves no chat (`agents.settle`)."""
    from datetime import timedelta

    from .models import Agent

    started, now = 0, timezone.now()
    for agent in Agent.objects.filter(
        this_computer.runs_q(), proactive__gt=0, project__deleted_at__isnull=True
    ).select_related('project'):
        last = agent.proactive_at
        if last is None:
            Agent.objects.filter(pk=agent.pk, proactive_at=None, proactive__gt=0).update(
                proactive_at=now
            )
            continue
        if (last and now - last < timedelta(hours=agent.proactive)) or agent.turns.filter(
            status='running'
        ).exists():
            continue
        if not Agent.objects.filter(pk=agent.pk, proactive_at=last, proactive__gt=0).update(
            proactive_at=now
        ):
            continue
        try:
            agents.start_turn(agent, routing.PROACTIVE_PROMPT, source='trigger', origin='proactive',
                              settings={'tools': routing.READ_ONLY})  # fmt: skip
            started += 1
        except Exception as exc:
            log.warning('proactive check for agent %s could not start: %s', agent.id, exc)
    return started


def receive(trigger_id: int, token: str, body: str, wait: bool = False) -> tuple[int, dict]:
    """(status, answer) for one webhook call. Unknown and wrong-token calls look the same."""
    t = AgentTrigger.objects.select_related('agent__project').filter(pk=trigger_id).first()
    if (
        t is None
        or t.kind != 'webhook'
        or not shared.token_ok(t.config.get('token_hash', ''), token)
    ):
        return 404, {'error': 'No such webhook.'}
    if not t.enabled:
        return 409, {'error': 'This webhook is turned off.'}
    if isinstance(payload := shared.parse(body), str):
        return 400, {'error': 'Send the body as JSON (or send none).'}
    if not shared.accepts(t.config.get('only'), payload):
        return 200, {'skipped': 'The event does not match the webhook filter.'}
    try:
        turn = fire(t, shared.render(t.config.get('prompt', ''), payload), 'webhook')
    except ValueError as exc:
        return 503, {'error': str(exc)}
    if not wait:
        return 202, {'turn_id': turn.id}
    deadline = time.monotonic() + WAIT_S
    while time.monotonic() < deadline:
        turn.refresh_from_db()
        if turn.status not in agents.ACTIVE:
            return 200, {'turn_id': turn.id, 'status': turn.status, 'answer': turn.final_text}
        time.sleep(1)
    return 202, {'turn_id': turn.id, 'status': 'running'}
