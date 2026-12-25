from django.db.models import Q

from agents_core import sessions

from .models import AgentTurn

MINE = ' (this chat, the part not replayed)'
SHOWN = 10
SNIPPET = 300
CAP = 8000
POOL = 300


def tool(turn, name, args) -> str:
    """Its other chats, read or searched. An answer that used a connection this turn may not use
    is neither matched nor read (`agents_seen.for_model`); one it reads is stamped on the turn."""
    agent = turn.agent
    done = agent.turns.filter(status=AgentTurn.Status.DONE).exclude(source='review')
    left = _left_out(turn, done)
    said = lambda t: left.get(t.id, t.final_text)
    words = str(args.get('query') or '').split()
    if chat := args.get('chat'):
        turns = list(done.filter(session=int(chat)).order_by('id'))
        if not turns:
            raise ValueError(f'You have no chat {chat}.')
        _carry(turn, turns, left)
        text = '\n\n'.join(f'[{t.started_at:%Y-%m-%d %H:%M}] {t.origin or "app"}\nMessage: {t.prompt}\n'
                           f'You answered: {said(t)}' for t in turns)  # fmt: skip
        return _window(text, words, int(args.get('before') or 0))
    if not words:
        raise ValueError('Give a query, or a chat id to read.')
    others, mine = done.exclude(session=turn.session), done.filter(pk__in=_not_replayed(turn))
    every = Q()
    for w in words:
        every &= _has(w, left)
    note = ''
    found, own = _one_per_chat(others, every, words, left), _one_per_chat(mine, every, words, left)
    if not found and not own:
        found, own = (
            _one_per_chat(others, _any(words, left), words, left),
            _one_per_chat(mine, _any(words, left), words, left),
        )
        note = f'No chat has all of these words; these hold the most of them: {" ".join(words)}\n\n'
    if not found and not own:
        return f'Nothing in your chats says {" ".join(words)}.'
    shown = found[: SHOWN - len(own)] + own  # its left-out part is what a long replay points at
    _carry(turn, shown, left)
    return note + '\n\n'.join(f'chat {t.session}{MINE if t.session == turn.session else ""}'
                              f' · {t.started_at:%Y-%m-%d %H:%M} · {t.origin or "app"}\n'
                              f'Message: {_cut(t.prompt)}\nYou answered: {_cut(said(t))}'
                              for t in shown)  # fmt: skip


def _not_replayed(turn) -> list[int]:
    """The asking chat's turns its replay left out (the box's `with_history`)."""
    past = list(turn.agent.turns.filter(session=turn.session, id__lt=turn.id,
                                        status=AgentTurn.Status.DONE)
                .order_by('id').values('id', 'prompt', 'final_text'))  # fmt: skip
    return [t['id'] for t in past[: len(past) - sessions.replayed(past)]]


def _left_out(turn, done) -> dict:
    from .agents_seen import for_model
    from .agents_sources import actor_of

    return for_model(actor_of(turn), done.exclude(used_sources=[]).only('id', 'used_sources'))


def _carry(turn, read, left) -> None:
    from .agents_seen import carry, fed

    carry(turn.pk, fed(read, left))


def _has(word, left) -> Q:
    return Q(prompt__icontains=word) | (Q(final_text__icontains=word) & ~Q(pk__in=list(left)))


def _any(words, left) -> Q:
    q = Q()
    for w in words:
        q |= _has(w, left)
    return q


def _hits(t, words, left) -> int:
    text = f'{t.prompt} {left.get(t.id, t.final_text)}'.lower()
    return sum(w.lower() in text for w in words)


def _one_per_chat(turns, match, words, left) -> list:
    best = {}
    for t in turns.filter(match).order_by('-id')[:POOL]:
        key = (-_hits(t, words, left), -t.pk)
        if t.session not in best or key < best[t.session][0]:
            best[t.session] = (key, t)
    ranked = sorted(best.values(), key=lambda kt: ('job' in kt[1].settings, *kt[0]))
    return [t for _, t in ranked]


def _window(text, words, before) -> str:
    end = len(text) - before
    low = text.lower()
    at = [i for i in (low.find(w.lower()) for w in words) if i >= 0]
    if at and not before:
        end = min(len(text), min(at) - CAP // 2 + CAP)
    start = max(0, end - CAP)
    end = max(start, end)
    out = text[start:end]
    if start:
        out = (
            f'({start} characters before this are left out; read them with before={len(text) - start})\n'
            + out
        )
    if end < len(text):
        out += (f'\n({len(text) - end} characters after this are left out; '
                f'read them with before={max(0, len(text) - end - CAP)})')  # fmt: skip
    return out


def _cut(text) -> str:
    text = ' '.join((text or '').split())
    return text if len(text) <= SNIPPET else text[:SNIPPET] + '…'
