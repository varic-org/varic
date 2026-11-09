import json
import logging

from django.db import transaction

from .models import AgentTurn

log = logging.getLogger('varic.devtools')

REVIEW_EVERY = 10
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
    'for one PR, error or fix. Adds and new skills are saved at once; any other change waits for '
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
    ):
        return
    done = agent.turns.filter(session=turn.session, status=AgentTurn.Status.DONE)
    if done.count() % REVIEW_EVERY:
        return
    lines = [f'Message: {t.prompt}\n{_did(t)}You answered: {t.final_text}'
             for t in done.order_by('-id')[:REVIEW_EVERY]][::-1]  # fmt: skip
    transcript = '\n\n'.join(lines)[-MAX_TRANSCRIPT:]
    transaction.on_commit(lambda: start(agent, PROMPT.format(transcript=transcript)))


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


def start(agent, prompt, origin='Memory review') -> None:
    """A hidden run on the agent's memory folder: this review, or its weekly tidy."""
    from . import agents

    tools = [t for t in agent.tools if t in FILE_TOOLS]
    try:
        agents.start_turn(agent, prompt, settings={'tools': tools}, source=SOURCE,
                          origin=origin, approvals='all', review=True)  # fmt: skip
    except Exception as exc:
        log.warning('memory review for agent %s could not start: %s', agent.pk, exc)
