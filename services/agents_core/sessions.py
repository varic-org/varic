import json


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
    lines = ['Conversation so far:']
    for t in past:
        lines += [f'User: {t["prompt"]}', f'You: {t["final_text"]}']
    return '\n'.join([*lines, '', f'User: {prompt}'])
