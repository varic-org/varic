"""The one way an event reaches an agent (R915, R916). Every source calls `post`, and only this
module makes an AgentTurn: a turn is one run, its events are what it answers.

There is no worker process. The box already waits for a run under its HostWork lease; `drain` is
the other half, a short idempotent step that turns waiting events into runs. It runs inline from
`post` (the event's own chat), from `settled` (a run ended), as the task `drain_agent_events`
submitted on commit, and from `agents_triggers.tick` every minute as the net."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.utils import timezone

from agents_core.login import harness_for
from core import background

from . import agents, agents_always, agents_login, execution
from .models import Agent, AgentEvent, AgentStep, AgentTrigger, AgentTurn, HostWork

log = logging.getLogger('varic.devtools')
Source, Status = AgentEvent.Source, AgentEvent.Status

RUN_KEYS = frozenset({'settings', 'origin', 'reply_to', 'approvals', 'job', 'review', 'steer'})
TURN_SOURCE = {Source.APP: 'ui', Source.REVIEW: 'review'}  # AgentTurn.source; the rest 'trigger'
ENDS = {'done': Status.DONE, 'failed': Status.FAILED, 'cancelled': Status.CANCELLED}
ALONE = (Source.PROACTIVE, Source.SCHEDULE, Source.CHECK, Source.COMMAND)
LEASE = timedelta(minutes=2)  # how long a resolver may take before another drain retries it
MAX_ATTEMPTS = 3
KEEP = timedelta(days=7)  # events no agent took
HEAD = '({n} messages came in while you were busy. Answer them together.)'
ANSWERED = 'That approval has already been answered.'


class Drop(Exception):
    """A resolver's "nothing runs for this": the reason is kept in `event.error`. `then` runs
    once the drop has committed."""

    def __init__(self, why: str, then: Callable[[], None] | None = None):
        super().__init__(why)
        self.then = then


@dataclass(frozen=True)
class Addressed:
    """A resolver's answer: whom a RECEIVED event is for, and what it tells them."""

    agent: Agent
    text: str
    session: int | None = None
    #: Else, the chat it continues: called with the agent's row locked, so two messages of one
    #: new Slack thread cannot both find "no chat yet". None (or no answer) = a new chat.
    continues: Callable[[Agent], int | None] | None = None
    trigger: AgentTrigger | None = None
    run: dict = field(default_factory=dict)
    payload: dict = field(default_factory=dict)
    #: Raises Drop when it may no longer start: asked with the agent's row locked, so of events
    #: handled at once each sees the ones before it.
    check: Callable[[], None] | None = None


def _resolvers() -> dict:
    """source -> resolve(event) -> Addressed, or raises Drop: the sources that need a second look
    (network, a model) before they are for anyone. Late imports: these modules import this one."""
    from . import agents_jobs, agents_triggers, chat_channels

    return {
        **{c.id: c.resolve for c in chat_channels.registry().values()},
        Source.SCHEDULE: agents_triggers.resolve,
        Source.CHECK: agents_jobs.resolve,
    }


def post(source, *, key: str = '', agent: Agent | None = None, session: int | None = None,
         text: str = '', by=None, trigger: AgentTrigger | None = None, payload: dict | None = None,
         **run) -> AgentEvent:  # fmt: skip
    """Write one event and return it.

    A `(source, key)` already written comes back as it stands, with `.duplicate`. A source with a
    resolver is written RECEIVED and the worker woken on commit. Any other gives `agent` and
    `text` (`session` None: a new chat); when its chat is free the run starts before this returns
    (`event.turn`), else it waits. Only Source.APP is refused up front (`agents.refusal`): a
    person is there to read why. Unattended sources fail in the open, as a failed turn."""
    if run.keys() - RUN_KEYS:
        raise TypeError(f'Unknown run keys: {sorted(run.keys() - RUN_KEYS)}')
    later = source in _resolvers()
    if later == (agent is not None):
        raise TypeError('A resolved source names no agent; every other source names one.')
    if key and (seen := AgentEvent.objects.filter(source=source, key=key).first()):
        seen.duplicate = True
        return seen
    fields = dict(source=source, key=key, trigger=trigger, sent_by=by, payload=payload or {})
    if later:
        with transaction.atomic():
            event = _create(Status.RECEIVED, fields)
            transaction.on_commit(_wake)
        return event
    if source != Source.APPROVAL:
        text = _message(agent, session, text)
        run['settings'] = _settings(agent, session, run.get('settings'))
        from . import workstream_chat

        if why := workstream_chat.stray(agent, session, run.get('review')) or workstream_chat.unpicked(agent, run['settings']):  # fmt: skip
            raise ValueError(why)
        if not run.get('review') and (mode := workstream_chat.approvals(agent, session, run.get('approvals'))):  # fmt: skip
            run['approvals'] = mode
        if source == Source.APP and (why := agents.refusal(agent, run['settings'])):
            raise why
    with transaction.atomic():
        locked = Agent.objects.select_for_update().get(pk=agent.pk)
        session = agents.new_chat(locked) if session is None else session
        event = _create(Status.PENDING, {**fields, 'agent': locked, 'session': session,
                                         'text': text, 'run': run})  # fmt: skip
        if not event.duplicate:
            _start(locked.pk, session)
            event.refresh_from_db()
    return event


def drain() -> int:
    """The worker's whole job, safe from anywhere, any number of times at once: say whom each
    RECEIVED event is for, then start every chat that has PENDING events and no run. Returns the
    runs started."""
    received = AgentEvent.objects.filter(status=Status.RECEIVED).order_by('id')
    chats = (AgentEvent.objects.filter(status=Status.PENDING)
             .order_by().values_list('agent_id', 'session').distinct())  # fmt: skip
    started = sum(resolve(e) for e in received)
    for agent_id, session in list(chats):
        try:
            started += _start(agent_id, session)
        except Exception:
            log.exception('agent %s chat %s: its waiting events could not start', agent_id, session)
    AgentEvent.objects.filter(agent__isnull=True, created_at__lt=timezone.now() - KEEP).delete()
    return started


def settled(turn: AgentTurn) -> None:
    """`agents.settle` calls this once a turn's end is written: its events end the same way, and
    the chat's next run starts."""
    AgentEvent.objects.filter(turn=turn, status=Status.RUNNING).update(status=ENDS[turn.status])
    _start(turn.agent_id, turn.session)


def waiting(agent: Agent, session: int):
    """The chat's messages that wait for its run to end, oldest first."""
    return agent.events.filter(session=session, status=Status.PENDING).order_by('id')


def cancel(event: AgentEvent) -> None:
    """A person takes back a message that still waits."""
    if not AgentEvent.objects.filter(pk=event.pk, status=Status.PENDING).update(
        status=Status.CANCELLED
    ):
        raise agents.Conflict('That message is no longer waiting.')


def asked(turn: AgentTurn) -> list[AgentEvent]:
    """The events a run answers, oldest first: not the answers and steers folded into it."""
    return [e for e in turn.events.all()
            if e.source != Source.APPROVAL and e.run.get('steer') != turn.id]  # fmt: skip


def lead(turn: AgentTurn) -> str:
    """What goes before a run's prompt when it answers several messages."""
    n = len(asked(turn))
    return HEAD.format(n=n) if n > 1 else ''


def note(agent: Agent, session: int, prompt: str, answer: str, origin: str, settings: dict,
         used_sources=()):  # fmt: skip
    """A finished turn written into a chat with no run of its own: a job's report, carrying what
    its run dialled."""
    return AgentTurn.objects.create(agent=agent, session=session, source='trigger', prompt=prompt,
                                    final_text=answer, status=AgentTurn.Status.DONE, origin=origin,
                                    settings=settings, ended_at=timezone.now(),
                                    used_sources=list(used_sources))  # fmt: skip


def resolve(event: AgentEvent) -> int:
    """RECEIVED -> PENDING (and its chat starts: 1 if a run did), DROPPED or FAILED. A resolver
    may call Slack or a model, so it runs with no transaction open, under a lease (`claimed_at`)
    instead: a worker that dies leaves the event to the next drain."""
    now = timezone.now()
    took = (AgentEvent.objects.filter(pk=event.pk, status=Status.RECEIVED)
            .filter(Q(claimed_at=None) | Q(claimed_at__lt=now - LEASE))
            .update(claimed_at=now, attempts=F('attempts') + 1))  # fmt: skip
    if not took:
        return 0
    event.refresh_from_db()
    if event.attempts > MAX_ATTEMPTS:
        _move(event, Status.FAILED, error='It could not be handled.')
        return 0
    try:
        return _address(event, _resolvers()[event.source](event))
    except Drop as drop:
        with transaction.atomic():
            if _move(event, Status.DROPPED, error=str(drop)) and drop.then:
                transaction.on_commit(drop.then)
    except Exception:
        log.exception('agent event %s could not be handled; a later drain tries again', event.pk)
    return 0


def take(waiting: list[AgentEvent]) -> list[AgentEvent]:
    """Pure. The events a free chat's next run answers: the oldest, and those right after it
    that are alike. The run takes its shape from the newest."""
    kind = _alike(waiting[0])
    batch = [waiting[0]]
    for e in waiting[1:]:
        if kind is None or _alike(e) != kind:
            break
        batch.append(e)
    return batch


# --- private ------------------------------------------------------------------------------


def _wake() -> None:
    from .tasks import drain_agent_events

    background.submit(drain_agent_events)


def _create(status, fields) -> AgentEvent:
    try:
        with transaction.atomic():
            event = AgentEvent.objects.create(status=status, **fields)
    except IntegrityError:
        event = fields['key'] and (AgentEvent.objects
                                   .filter(source=fields['source'], key=fields['key']).first())  # fmt: skip
        if not event:
            raise
        event.duplicate = True
        return event
    event.duplicate = False
    return event


def _message(agent, session, text) -> str:
    if agent.project is not None and agent.project.deleted_at:
        raise ValueError(f'Project "{agent.project.name}" was deleted.')
    if not isinstance(text, str) or not text.replace('\x00', '').strip():
        raise ValueError('Write a message first.')
    if session is not None:
        if type(session) is not int:
            raise ValueError('A chat is a number.')
        from . import workstream_chat

        if not workstream_chat.is_chat(agent, session):  # its chat exists before its first turn
            agents._chat(agent, session)
        elif why := workstream_chat.held(agent, session):
            raise ValueError(why)
    return text.replace('\x00', '')


def _settings(agent, session, given) -> dict:
    if given is None:
        given = agents._chat_settings(agent, session) if session is not None else {}
    return agents.resolve(agent, given)


def _move(event, status, **fields) -> int:
    return AgentEvent.objects.filter(pk=event.pk, status=event.status).update(
        status=status, **fields
    )


def _address(event: AgentEvent, to: Addressed) -> int:
    with transaction.atomic():
        agent = Agent.objects.select_for_update().get(pk=to.agent.pk)
        if to.check is not None:
            to.check()
        session = to.session
        if session is None and to.continues is not None:
            session = to.continues(agent)
        if session is None:
            session = agents.new_chat(agent)
        settings = _settings(agent, session, to.run.get('settings'))
        moved = AgentEvent.objects.filter(pk=event.pk, status=Status.RECEIVED).update(
            status=Status.PENDING, agent=agent, session=session, text=to.text,
            trigger=to.trigger or event.trigger, run={**to.run, 'settings': settings},
            payload={**event.payload, **to.payload}, claimed_at=None,
        )  # fmt: skip
        return _start(agent.pk, session) if moved else 0


def _start(agent_id: int, session: int) -> int:
    """One chat's step, under its agent's row lock: a running turn takes what folds into it and
    the rest waits; a free chat starts one run from what waits. 1 if a run started. Behind the
    lock stands `one_active_turn_per_chat`: a second run for a chat cannot be written at all."""
    with transaction.atomic():
        agent = (Agent.objects.select_for_update(of=('self',)).select_related('project')
                 .filter(pk=agent_id).first())  # fmt: skip
        if agent is None:
            return 0
        return _step(agent, session)


def _step(agent: Agent, session: int) -> int:
    waits = list(agent.events.filter(session=session, status=Status.PENDING).order_by('id'))
    if not waits:
        return 0
    active = (agent.turns.filter(session=session, status__in=agents.ACTIVE)
              .select_related('work').first())  # fmt: skip
    for e in waits:
        if _folds(e, active):
            _feed(e, active)
    waits = [e for e in waits if e.status == Status.PENDING]
    if active is not None or not waits:
        return 0
    batch = take(waits)
    turn = _turn(agent, session, batch)
    AgentEvent.objects.filter(pk__in=[e.pk for e in batch]).update(turn=turn, status=Status.RUNNING)
    if why := agents.refusal(agent, turn.settings, unattended=True):
        agents.settle(turn, AgentTurn.Status.FAILED, error=str(why))
        return 0
    agents._dispatch(turn)
    return 1


def _turn(agent: Agent, session: int, batch: list[AgentEvent]) -> AgentTurn:
    last = batch[-1]
    r = last.run
    settings = {**(r.get('settings') or {}),
                **{k: r[k] for k in ('approvals', 'job', 'review') if r.get(k)},
                **{k: last.payload[k] for k in ('where', 'tz', 'quiet') if k in last.payload}}  # fmt: skip
    reply_to = r.get('reply_to') or {}
    if not reply_to:
        began = agent.turns.filter(session=session, reply_to__has_key='channel').order_by('-id')
        if thread := began.values_list('reply_to', flat=True).first():
            settings['slack_thread'] = thread
    return AgentTurn.objects.create(
        agent=agent, session=session, source=TURN_SOURCE.get(last.source, 'trigger'),
        prompt='\n\n'.join(e.text for e in batch), settings=settings, trigger_id=last.trigger_id,
        origin=r.get('origin') or '', reply_to=reply_to, sent_by_id=last.sent_by_id,
    )  # fmt: skip


def asker(e: AgentEvent) -> tuple:
    """Who asked: the member who sent it in the app, and the person a channel named. A run reads
    its sources as its asker (`agents_sources.actor_of`)."""
    said = e.payload.get('invoker') or {}
    return e.sent_by_id, str(said.get('via') or ''), str(said.get('ref') or '')


def _alike(e: AgentEvent):
    """What must match for events to share a run; None for one that runs alone. The asker is
    part of it, so two people never share one run."""
    r = e.run
    if r.get('job') or r.get('review') or e.payload.get('files') or e.source in ALONE:
        return None
    return (e.source, bool(r.get('reply_to')), bool(e.payload.get('quiet')), r.get('approvals', ''),
            json.dumps(r.get('settings'), sort_keys=True), asker(e))  # fmt: skip


def _folds(e: AgentEvent, active: AgentTurn | None) -> bool:
    """Whether a waiting event goes into the running turn instead of the next run: an answer to
    one of its approval cards, or a steer when its harness is Pi. An answer with no such run
    fails: nothing is waiting for it."""
    live = (active is not None and active.status == AgentTurn.Status.RUNNING
            and active.work_id is not None)  # fmt: skip
    if e.source == Source.APPROVAL:
        ok = live and AgentStep.objects.filter(pk=int(e.key), turn=active).exists()
        if not ok and _move(e, Status.FAILED, error=ANSWERED):
            e.status = Status.FAILED
        return ok
    if not live or e.run.get('steer') != active.id:
        return False
    if asker(e) != _asker_of(active):  # another person's run: it waits as theirs
        return False
    provider = agents_login.pick(execution.of_agent(active.agent), active.agent.provider)
    return bool(provider) and harness_for(provider) == 'pi'


def _asker_of(turn: AgentTurn) -> tuple:
    """Its asker (`asker`): its sender, and the person its latest message from a channel named."""
    named = turn.events.filter(payload__has_key='invoker').order_by('-id').first()
    said = (named.payload['invoker'] if named else None) or {}
    return turn.sent_by_id, str(said.get('via') or ''), str(said.get('ref') or '')


def _feed(e: AgentEvent, turn: AgentTurn) -> None:
    """Hand a folded event to the turn's box through HostWork.inbox (the wire to a live run). It
    ends when the turn does."""
    p = e.payload
    if e.source == Source.APPROVAL:
        item = {'kind': 'approval', 'approval': p['id'], 'decision': p['decision'],
                'always': p['always']}  # fmt: skip
        if p['always']:
            agents_always.save(AgentStep.objects.select_related('turn').get(pk=int(e.key)),
                                p['decision'])  # fmt: skip
    else:
        item = {'kind': 'steer', 'message': e.text}
    work = HostWork.objects.select_for_update().get(pk=turn.work_id)
    items = list(work.inbox or [])
    n = max([i.get('id', 0) for i in items] + [work.inbox_acked]) + 1
    work.inbox = [*items, {**item, 'id': n}]
    work.save(update_fields=['inbox', 'updated_at'])
    if _move(e, Status.RUNNING, turn=turn):
        e.status = Status.RUNNING
