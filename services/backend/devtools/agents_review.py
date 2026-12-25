import json
import logging

from .models import AgentStep, AgentTurn

log = logging.getLogger('varic.devtools')

REVIEW_EVERY = 10
REVIEW_STEPS = 40
#: A chat-built workstream's agent, and how many of its turns one review reads.
BUILT, SHIP_TURNS = 'workstream', 40
#: The Chrome extension's builder: its chats are builds, never reviewed.
BUILDS = 'extension-builder'
SAVING = ('memory', 'skill')
SOURCE = 'review'
FILE_TOOLS = ('read', 'ls', 'find', 'grep')
MAX_TRANSCRIPT = 24000
MAX_CALLS, MAX_CALL = 30, 200
PROMPT = (
    'Review this conversation from one of your chats and decide whether anything in it should be '
    'kept in your memory folder, by the rules in "Your memory" in your instructions: how-to in '
    'the skill for that kind of task, facts in the notes. Keep rules, not the story of this chat: '
    'no PR numbers or quotes, and no methods that did not work. Patch an entry or improve a skill '
    'that already says it instead of adding another, and name a skill for a kind of task, never '
    "for one PR, error or fix. Save only facts grounded in this chat. Never infer a person's "
    'traits, and never turn a one-off request into a standing preference. Never save a setup '
    "failure, a claim that a tool does not work, or an attempt that never worked. A person's "
    'correction is the strongest signal: patch the skill that was used. Adds and new skills are saved at once; any other change waits for '
    'a person to approve it. If nothing is worth keeping, change nothing and answer "Nothing to '
    'save."\n\n'
    '--- The conversation ---\n{transcript}'
)


def maybe(turn: AgentTurn) -> None:
    """After a finished turn: start the chat's review when its turn count comes round."""
    agent = turn.agent
    if (
        turn.status != AgentTurn.Status.DONE
        or turn.source == SOURCE
        or turn.origin == 'proactive'
        or 'job' in turn.settings
        or agent.template == BUILT  # reviewed when it ships
        or agent.template == BUILDS
    ):
        return
    done = agent.turns.filter(session=turn.session, status=AgentTurn.Status.DONE)
    span = _span(done)
    calls = AgentStep.objects.filter(turn__in=span, kind='tool_call')
    if done.count() % REVIEW_EVERY and calls.count() < REVIEW_STEPS:
        return
    _review(agent, turn, span, REVIEW_EVERY)


def shipped(agent, session: int) -> None:
    """A workstream's chat is reviewed when it ships: once for all its turns since the last."""
    span = _span(agent.turns.filter(session=session, status=AgentTurn.Status.DONE))
    last = span.order_by('-id').first()
    if last is not None:
        _review(agent, last, span, SHIP_TURNS)


def _span(done):
    """The finished turns since the chat's last review."""
    mark = done.filter(settings__reviewed=True).order_by('-id').values_list('id', flat=True).first()
    return done.filter(id__gt=mark or 0)


def _review(agent, last: AgentTurn, span, turns: int) -> None:
    """Mark `last` as reviewed and review the newest `turns` of `span`, unless they saved."""
    calls = AgentStep.objects.filter(turn__in=span, kind='tool_call')
    names = list(calls.values_list('name', flat=True))
    from .agents_seen import for_model
    from .connection_scope import through

    shown = list(span.order_by('-id')[:turns])[::-1]
    left = for_model(through(agent), shown)  # memory is read in every chat, by anyone
    lines = [f'Message: {t.prompt}\n{"" if t.id in left else _did(t)}'
             f'You answered: {left.get(t.id, t.final_text)}' for t in shown]  # fmt: skip
    AgentTurn.objects.filter(pk=last.pk).update(settings={**last.settings, 'reviewed': True})
    if any(n.split('__')[-1] in SAVING for n in names):
        return
    transcript = '\n\n'.join(lines)[-MAX_TRANSCRIPT:]
    start(agent, PROMPT.format(transcript=transcript), key=str(last.pk))


def _did(turn) -> str:
    steps = list(turn.steps.filter(kind__in=('tool_call', 'tool_result')).order_by('seq'))
    failed = {
        (s.payload or {}).get('id')
        for s in steps
        if s.kind == 'tool_result' and (s.payload or {}).get('error')
    }
    calls = [f'- {s.name} {json.dumps((s.payload or {}).get("args"))[:MAX_CALL]}'
             f'{" (failed)" if (s.payload or {}).get("id") in failed else ""}'
             for s in steps if s.kind == 'tool_call'][:MAX_CALLS]  # fmt: skip
    return 'Your tool calls:\n' + '\n'.join(calls) + '\n' if calls else ''


def start(agent, prompt, origin='Memory review', key='') -> None:
    """A hidden run on the agent's memory folder: this review (`key`: the turn it follows), or
    its weekly tidy."""
    from . import agents_inbox

    tools = [t for t in agent.tools if t in FILE_TOOLS]
    try:
        agents_inbox.post(agents_inbox.Source.REVIEW, key=key, agent=agent, text=prompt,
                          settings={'tools': tools}, origin=origin, approvals='all', review=True)  # fmt: skip
    except Exception as exc:
        log.warning('memory review for agent %s could not start: %s', agent.pk, exc)
