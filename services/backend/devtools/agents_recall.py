from django.db.models import Q

from .models import AgentTurn

SHOWN = 10
SNIPPET = 300
CAP = 8000


def tool(turn, name, args) -> str:
    agent = turn.agent
    done = agent.turns.filter(status=AgentTurn.Status.DONE).exclude(source='review')
    if chat := args.get('chat'):
        turns = done.filter(session=int(chat)).order_by('id')
        if not turns.exists():
            raise ValueError(f'You have no chat {chat}.')
        text = '\n\n'.join(f'[{t.started_at:%Y-%m-%d %H:%M}] {t.origin or "app"}\nMessage: {t.prompt}\n'
                           f'You answered: {t.final_text}' for t in turns)  # fmt: skip
        return text if len(text) <= CAP else text[-CAP:] + '\n(the start is cut: this is its end)'
    words = str(args.get('query') or '').split()
    if not words:
        raise ValueError('Give a query, or a chat id to read.')
    for w in words:
        done = done.filter(Q(prompt__icontains=w) | Q(final_text__icontains=w))
    found = list(done.exclude(pk=turn.pk).order_by('-id')[:SHOWN])
    if not found:
        return f'Nothing in your chats says {" ".join(words)}.'
    return '\n\n'.join(f'chat {t.session} · {t.started_at:%Y-%m-%d %H:%M} · {t.origin or "app"}\n'
                       f'Message: {_cut(t.prompt)}\nYou answered: {_cut(t.final_text)}'
                       for t in found)  # fmt: skip


def _cut(text) -> str:
    text = ' '.join((text or '').split())
    return text if len(text) <= SNIPPET else text[:SNIPPET] + '…'
