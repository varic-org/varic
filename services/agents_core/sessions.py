import json

from .events import clip

MAX_ANSWER, MAX_HISTORY = 3000, 24000
OLDER = (
    '(The older part of this chat is left out. Find it with search_chats: give query a word from '
    'it, then read the chat from the hit with chat.)'
)


def resume_id(path, harness, workdir):
    """The native session to resume, or None when this harness has not held the chat."""
    try:
        state = json.loads((path / 'chat.json').read_text())
    except (OSError, ValueError):
        return None
    same = state.get('harness') == harness and state.get('workdir') == workdir
    return state.get('id') if same else None


def save(path, harness, session_id, workdir):
    state = {'harness': harness, 'id': session_id, 'workdir': workdir}
    (path / 'chat.json').write_text(json.dumps(state))


def with_history(prompt, past):
    """The chat so far, written out, for a session that starts empty. `past`: [{prompt,
    final_text}] of the earlier finished exchanges, oldest first."""
    if not past:
        return prompt
    exchanges = [_exchange(t) for t in past]
    kept = exchanges[len(exchanges) - replayed(past) :]
    head = ['Conversation so far:', *([OLDER] if len(kept) < len(exchanges) else [])]
    return '\n'.join([*head, *kept, '', f'User: {prompt}'])


def replayed(past) -> int:
    """How many of the newest exchanges of `past` `with_history` writes out; the rest is left
    out (and found with search_chats)."""
    used = n = 0
    for t in reversed(past):
        size = len(_exchange(t))
        if n and used + size > MAX_HISTORY:
            break
        used, n = used + size, n + 1
    return n


def _exchange(t) -> str:
    return f'User: {t["prompt"]}\nYou: {clip(t["final_text"], MAX_ANSWER)}'
