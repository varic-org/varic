"""What an agent turn returned is shown to, and fed back for, only someone who may use every
still-existing connection it dialled (`AgentTurn.used_sources`). A viewer reads as themselves
with what the agent was given (`connection_scope.through`): they could ask the agent anyway.

A hidden turn keeps the person's prompt, its status and its file changes; its answer, steps,
live text and error are not sent, and `hidden_by` names the connections. A turn with no stamp
shows."""

from __future__ import annotations

import json
from types import SimpleNamespace

from django.db import transaction
from django.db.models import OuterRef, Subquery

from . import agents, connection_scope, hidden_words
from .connection_scope import through
from .models import AgentStep, AgentTurn

GONE = 'That approval does not exist.'


def hidden(actor, turns) -> dict:
    """`{turn id: [connection names]}` for each of `turns` that `actor` may not see."""
    return connection_scope.hidden_by(actor, turns)


def of(viewer, turn) -> list:
    return hidden(through(turn.agent, viewer), [turn]).get(turn.id, [])


def masked(out: dict, names: list) -> dict:
    out['hidden_by'] = names
    if names:
        out.update(final_text='', error=None)
    return out


def turn(viewer, t) -> dict:
    return masked(agents.turn_out(t), of(viewer, t))


def turns(viewer, agent, found) -> list:
    found = list(found)
    closed = hidden(through(agent, viewer), found)
    return [masked(agents.turn_out(t), closed.get(t.id, [])) for t in found]


def steps(viewer, t, after: int = 0) -> dict:
    if names := of(viewer, t):
        return {'turn_status': t.status, 'steps': [], 'hidden_by': names}
    return {**agents.steps(t, after), 'hidden_by': []}


def agent(viewer, a, out: dict) -> dict:
    """`agents.agent_out(a)` with its last turn as `viewer` may see it. A list reads each last
    turn's stamp with the agents (`with_last_used`)."""
    if last := out.get('last_turn'):
        if getattr(a, 'last_id', None) == last['id']:
            used = a.last_used
            row = SimpleNamespace(
                id=last['id'], used_sources=json.loads(used) if isinstance(used, str) else used
            )
        else:
            row = a.turns.only('id', 'used_sources').filter(pk=last['id']).first()
        masked(last, hidden(through(a, viewer), [row]).get(last['id'], []))
    return out


def with_last_used(agents):
    """`agents` with their last turn's id and stamp, read in the same query."""
    last = AgentTurn.objects.filter(agent=OuterRef('pk')).order_by('-id')
    return agents.annotate(last_id=Subquery(last.values('id')[:1]),
                           last_used=Subquery(last.values('used_sources')[:1]))  # fmt: skip


def sessions(viewer, a, q: str = '') -> list:
    from . import agents_chats

    return agents_chats.sessions(a, q, viewer.pk, actor=through(a, viewer))


def approval(user, aid: str) -> None:
    """An approval in a turn `user` may not see is one they cannot answer: not found."""
    step = (AgentStep.objects.filter(kind='approval', payload__id=aid, turn__agent__in=agents.visible(user))
            .select_related('turn__agent').first())  # fmt: skip
    if step is not None and of(user, step.turn):
        raise LookupError(GONE)


def for_model(actor, turns) -> dict:
    """`{turn id: what the model reads in place of its answer}` for each of `turns` that `actor`
    may not use."""
    return {tid: hidden_words.left_out(names) for tid, names in hidden(actor, turns).items()}


def fed(turns, left) -> set:
    """The connections behind what the model is given of `turns` (those not in `left`)."""
    return {i for t in turns if t.id not in left for i in t.used_sources or ()}


def carry(turn_pk, ids) -> None:
    """What the model is given from the past is part of what this turn read: stamp it too."""
    if not (ids := {i for i in ids if type(i) is int}):
        return
    with transaction.atomic():
        row = AgentTurn.objects.select_for_update().only('used_sources').get(pk=turn_pk)
        have = list(row.used_sources or [])
        if new := sorted(ids - set(have)):
            AgentTurn.objects.filter(pk=turn_pk).update(used_sources=have + new)


def closed_to_all(turn) -> list:
    """The connections this chat used that not everyone talking to the agent may use: what is
    kept from it (memory, a job's prompt) is read in every chat, Slack's too."""
    chat = AgentTurn.objects.filter(agent_id=turn.agent_id, session=turn.session, id__lte=turn.pk)
    used = {i for ids in chat.values_list('used_sources', flat=True) for i in ids or ()}
    return connection_scope.blocked_names(through(turn.agent), used) if used else []
