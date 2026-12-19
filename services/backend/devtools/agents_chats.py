from __future__ import annotations

from itertools import chain

from django.db.models import Count, Q

from . import agents_slack_read
from .agents import _iso
from .models import Agent


def sessions(agent: Agent, q: str = '') -> list[dict]:
    turns = agent.turns.order_by('id').annotate(
        tools=Count('steps', filter=Q(steps__kind='tool_call'))
    )
    chats: dict = {}
    for t in turns:
        chats.setdefault(t.session, []).append(t)
    titles, needle, out = agent.titles or {}, q.strip().lower(), []
    for session, ts in chats.items():
        first, last, title = ts[0], ts[-1], titles.get(str(session), '')
        shown, match = title or agents_slack_read.title(first), ''
        if needle:
            # As the list shows it first; else the one line that has the word, wherever it is.
            texts = (text for t in ts for text in (t.prompt, t.final_text))
            lines = (line.strip() for text in texts for line in text.split('\n'))
            match = next((x for x in chain([shown], lines) if needle in x.lower()), '')
            if not match:
                continue
        out.append({'session': session, 'title': shown, 'renamed': bool(title), 'turns': len(ts),
                    'source': first.source, 'origin': first.origin, 'trigger_id': first.trigger_id, 'status': last.status,
                    'waiting': last.waiting,
                    'steps': last.tools, 'answer': last.final_text, 'error': last.error,
                    'started_at': _iso(first.started_at),
                    'last_at': _iso(last.ended_at or last.started_at), 'match': match})  # fmt: skip
    return sorted(out, key=lambda c: c['last_at'], reverse=True)
