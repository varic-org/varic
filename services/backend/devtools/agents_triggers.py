from __future__ import annotations

import logging
import time

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from agents_core import routing
from agents_core import triggers as shared

from . import agents, chat_channels, outside_people
from . import agents_inbox as inbox
from . import agents_inbox_keys as keys
from .models import AgentEvent, AgentTrigger, AgentTurn

Source = AgentEvent.Source
MAX_INPUT = 2000
DELIVERY_HEADERS = ('Idempotency-Key', 'X-GitHub-Delivery', 'webhook-id')
EVENT_HEADER = 'X-GitHub-Event'

log = logging.getLogger('varic.devtools')

KINDS = ('schedule', 'webhook', 'mention', 'match', 'router', 'watch')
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
    if 'person' in config:
        if kind != 'webhook':
            raise ValueError('Only a webhook names who sent it.')
        outside_people.check_mapping(config['person'])
    shared.check(kind, config)
    if chat_channels.for_trigger(kind) and not config.get('channel_id'):
        raise ValueError(f'Pick a {chat_channels.names_for(kind)} channel.')
    if 'app' in config:
        app = chat_channels.registry().get(config['app'])
        channel = str(config.get('channel_id') or '')
        if not app or kind not in app.trigger_kinds:
            raise ValueError(
                f'A {kind} trigger listens in {chat_channels.names_for(kind) or "no chat app"}.'
            )
        if channel != chat_channels.ANY and not app.names_channel(channel):
            raise ValueError(f'That channel is not in {app.name}.')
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
    'from_quiet',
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
    if t.kind == 'webhook':
        row['fields'] = shared.fields(shared.template(t.config))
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
        for kept in ('only', 'person'):  # the trigger form neither shows nor sends these
            if kept in t.config:
                config.setdefault(kept, t.config[kept])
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


def fire(t: AgentTrigger, prompt: str = '', origin: str = '', by=None) -> AgentTurn | None:
    """Fire `t` now, as `by` pressing Test: a webhook as if called with `prompt`, any other kind
    as if it came due. The run is `by`'s, with their access. -> its turn, once it has started."""
    if t.kind == 'webhook':
        return _hook(t, '', prompt, origin, by=by).turn
    e = inbox.post(Source.SCHEDULE, trigger=t, payload={'origin': origin} if origin else {}, by=by)
    inbox.resolve(e)
    e.refresh_from_db()
    if e.status in (AgentEvent.Status.DROPPED, AgentEvent.Status.FAILED):
        raise ValueError(e.error or 'It did not run.')
    return e.turn


def run_with(t: AgentTrigger, inputs, by=None) -> AgentTurn:
    """`by` starts a webhook trigger's run by hand, with their access: its prompt filled from
    `inputs` (field -> text), on or paused, past its filter."""
    wanted = shared.fields(shared.template(t.config)) if t.kind == 'webhook' else []
    if not wanted:
        raise ValueError('This trigger’s prompt takes no inputs.')
    if not isinstance(inputs, dict) or set(inputs) - set(wanted):
        raise ValueError(f'Give inputs for any of: {", ".join(wanted)}.')
    if any(not isinstance(v, str) or len(v) > MAX_INPUT for v in inputs.values()):
        raise ValueError(f'Each box takes text, up to {MAX_INPUT:,} characters.')
    given = {k: v.strip() for k, v in inputs.items() if v.strip()}
    if not given:
        raise ValueError('Fill in at least one field.')
    if why := agents.refusal(t.agent, agents.resolve(t.agent, {}), unattended=True):
        raise why
    prompt = shared.render(shared.template(t.config), shared.filled(given))
    return _hook(t, '', prompt, f'Run with {", ".join(given.values())}', by=by).turn


def _hook(t, delivery, prompt, origin='webhook', invoker=None, by=None):
    AgentTrigger.objects.filter(pk=t.pk).update(last_fired_at=timezone.now())
    if invoker:
        outside_people.record(t.agent.workspace_id, invoker)
    return inbox.post(Source.WEBHOOK, key=keys.webhook(t.pk, delivery), agent=t.agent, trigger=t,
                      by=by, payload={'invoker': invoker} if invoker else None,
                      text=prompt or t.config.get('prompt') or 'Do your job.',
                      origin=origin[: shared.MAX_ORIGIN], approvals=t.config.get('approvals', ''))  # fmt: skip


def resolve(event: AgentEvent) -> inbox.Addressed:
    """The inbox's schedule resolver: a schedule or job that came due, said as its run. A job's
    check may fetch a URL or ask the box first; a one-time job ends here."""
    from . import agents_jobs

    found = AgentTrigger.objects.filter(pk=event.trigger_id).select_related('agent__project')
    if event.payload.get('origin') != 'test':  # Test fires a trigger that is off, too
        found = found.filter(enabled=True)
    t = found.first()
    if t is None:
        raise inbox.Drop('The trigger is off or gone.')
    AgentTrigger.objects.filter(pk=t.pk).update(last_fired_at=timezone.now())
    if agents_jobs.is_job(t):
        text = agents_jobs.run_prompt(t)
        once = 'at' in t.config
        if text is None:
            if once and 'script' not in t.config.get('check', {}):
                t.delete()
            raise inbox.Drop('The check saw no change, or the box was asked to run it.')
        if once:
            AgentTrigger.objects.filter(pk=t.pk).update(enabled=False)
        return job(t, text)
    origin = event.payload.get('origin') or shared.describe(t.kind, t.config)

    def last_chat(agent):
        if t.kind != 'schedule' or not t.config.get('continue'):
            return None
        last = AgentTurn.objects.filter(trigger=t, agent=agent).order_by('-id').first()
        return last.session if last else None

    return inbox.Addressed(agent=t.agent, text=t.config.get('prompt') or 'Do your job.', trigger=t,
                           continues=last_chat, run={'origin': origin[: shared.MAX_ORIGIN],
                                                     'approvals': t.config.get('approvals', '')})  # fmt: skip


def job(t: AgentTrigger, text: str) -> inbox.Addressed:
    """A job's run: in the chat its runs share, made at its first run."""

    def chat(agent):
        had = t.config.get('chat')
        if had is not None and agent.turns.filter(session=had).exists():
            return had
        made = agents.new_chat(agent)
        AgentTrigger.objects.filter(pk=t.pk).update(config={**t.config, 'chat': made})
        return made

    what = shared.describe(t.kind, t.config)
    quiet = {'quiet': True} if t.config.get('from_quiet') else {}
    return inbox.Addressed(agent=t.agent, text=text, trigger=t, continues=chat, payload=quiet, run={
        'origin': f'Job {t.id} · {what}'[: shared.MAX_ORIGIN],
        'reply_to': t.config.get('reply_to') or {}, 'approvals': t.config.get('approvals', ''),
        'job': {'id': t.id, 'report_to': t.config['session'], 'quiet': bool(t.config.get('quiet')),
                'once': 'at' in t.config, 'what': what}})  # fmt: skip


def fires(listed, limit: int = 20) -> list[dict]:
    """Trigger turns of the `listed` agents, newest first; one whose trigger was deleted
    stays, with no kind."""
    turns = (AgentTurn.objects.filter(agent__in=listed, source='trigger')
             .exclude(origin='proactive').select_related('agent', 'trigger')
             .order_by('-id')[:limit])  # fmt: skip
    return [{'turn_id': t.id, 'trigger_id': t.trigger_id, 'agent_id': t.agent_id,
             'agent_name': t.agent.name, 'kind': t.trigger and t.trigger.kind, 'origin': t.origin,
             'status': t.status, 'started_at': t.started_at.isoformat(),
             'ended_at': t.ended_at.isoformat() if t.ended_at else None} for t in turns]  # fmt: skip


def tick() -> int:
    """Every enabled schedule whose time has come is an event, and its next time is set, in one
    transaction. A schedule missed while beat was down fires once, not once per missed slot.
    Then the inbox drains (the net for a lost wake). Returns the runs started."""
    due = AgentTrigger.objects.filter(
        kind='schedule',
        enabled=True,
        next_fire_at__lte=timezone.now(),
        agent__project__deleted_at__isnull=True,
    )
    for t in due.select_related('agent__project'):
        try:
            after = _next(t)
        except ValueError as exc:  # it can never fire: turn it off, keep the rest going
            log.warning('agent trigger %s has a broken schedule: %s', t.id, exc)
            AgentTrigger.objects.filter(pk=t.pk).update(enabled=False)
            continue
        with transaction.atomic():
            if AgentTrigger.objects.filter(pk=t.pk, next_fire_at=t.next_fire_at).update(
                next_fire_at=after
            ):
                inbox.post(Source.SCHEDULE, key=keys.schedule(t.pk, t.next_fire_at), trigger=t)
    from . import agents_memory

    return inbox.drain() + proactive() + agents_memory.tidy_due()


def proactive() -> int:
    """Agents due a proactive check: idle, and a slot of their cron has passed since the last check.
    Read-only tools; a run with nothing to raise leaves no chat (`agents.settle`)."""
    from .models import Agent

    started, now = 0, timezone.now()
    for agent in (
        Agent.objects.filter(project__deleted_at__isnull=True)
        .exclude(proactive='')
        .select_related('project')
    ):
        last = agent.proactive_at
        if last is None:
            Agent.objects.filter(pk=agent.pk, proactive_at=None).exclude(proactive='').update(
                proactive_at=now
            )
            continue
        try:
            due = routing.proactive_due(agent.proactive, agent.proactive_tz, last, now)
        except ValueError as exc:
            log.warning('agent %s has a broken proactive schedule: %s', agent.id, exc)
            continue
        if not due or agent.turns.filter(status='running').exists():
            continue
        try:
            with transaction.atomic():
                if not Agent.objects.filter(pk=agent.pk, proactive_at=last).update(
                    proactive_at=now
                ):
                    continue
                e = inbox.post(Source.PROACTIVE, key=keys.proactive(agent.pk, now), agent=agent,
                               text=routing.PROACTIVE_PROMPT, origin='proactive',
                               settings={'tools': routing.READ_ONLY})  # fmt: skip
            started += e.turn_id is not None
        except Exception as exc:
            log.warning('proactive check for agent %s could not start: %s', agent.id, exc)
    return started


def delivery(headers) -> str:
    """A sender's own id for one webhook call, from either listener's headers."""
    return next(filter(None, map(headers.get, DELIVERY_HEADERS)), '')


def receive(trigger_id: int, token: str, body: str, wait: bool = False,
            delivery: str = '', event: str = '') -> tuple[int, dict]:  # fmt: skip
    """(status, answer) for one webhook call. Unknown and wrong-token calls look the same. A
    sender's retry of one `delivery` (its own id for the call) is the same event: one run. A
    GitHub trigger runs only for its `event` (the X-GitHub-Event header) in its repo."""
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
    origin, template = 'webhook', t.config.get('prompt', '')
    if github := t.config.get('github'):
        if not shared.github_accepts(github, event, payload):
            return 200, {'skipped': 'Not the GitHub event or repository this trigger listens to.'}
        from . import agents_gh_own

        if github['event'] == shared.ASKED and not agents_gh_own.asked(t.agent, payload):
            return 200, {'skipped': 'The reviewer asked is not the account this agent acts as.'}
        origin, template = shared.github_run(github, payload)[0], shared.template(t.config)
    invoker = (outside_people.from_github(payload) if github
               else outside_people.from_webhook(t.config.get('person'), payload))  # fmt: skip
    try:
        turn = _hook(t, delivery, shared.render(template, payload), origin, invoker).turn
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
