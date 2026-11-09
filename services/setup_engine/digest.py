"""What a resumed setup run needs to pick up where the last one paused, in the agent's words.
Split from `conversation.py` at the 500-line wall.
"""

from __future__ import annotations

from setup_core.frames import why_not_recorded


def _unrun(c: dict) -> bool:
    return bool(c.get('waiting') or c.get('granted'))


def digest(conv) -> str:
    """What a resumed run needs to pick up where this one paused, in the agent's words:
    what the person said and answered, the last verdict, and the last commands."""
    parts = []
    said = [e['said'] for e in conv.inbox.transcript if 'said' in e]
    answers = [e for e in conv.inbox.transcript if 'answered' in e]
    if conv.resumed_from:
        parts.append(conv.resumed_from)
    if said:
        parts.append('You were told:\n' + '\n'.join(f'- {s}' for s in said))
    if answers:
        parts.append(
            'Answers you got:\n' + '\n'.join(f'- {a["asked"]} -> {a["answered"]}' for a in answers)
        )
    if conv.secrets.saved:
        parts.append(
            'Saved as project secrets, in the environment of every command (use them by '
            'name): ' + ', '.join(conv.secrets.saved)
        )
    out = conv.outcome or {}
    if out:
        verdict = 'verified' if out.get('verified') else 'not verified'
        why = why_not_recorded(out)
        parts.append(f'Last verdict: {verdict}{f" ({why})" if why else ""}.')
        if out.get('runbook'):
            parts.append('Runbook draft:\n' + out['runbook'][-3000:])
    tail = (conv.shell.log if conv.shell else out.get('commands') or [])[-15:]
    if tail:
        parts.append(
            'Last commands:\n'
            + '\n'.join(
                f'- {" ".join(c.get("argv") or [c.get("write", "")])}'
                f' -> {c.get("refused") or ("asked, not run" if _unrun(c) else c.get("exit_code", "ok"))}'
                for c in tail
            )
        )
    return '\n\n'.join(parts)
