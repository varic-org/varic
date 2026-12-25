from __future__ import annotations

from itertools import chain

from django.db.models import Count, Q

from . import agent_usage, agents_slack_read
from .agents import _iso
from .models import Agent


def _by(first, viewer_id) -> str:
    """The person who started a chat from outside the app, by no trigger of the agent's."""
    who = first.sent_by if first.source == 'trigger' and not first.trigger_id else None
    if who is None:
        return ''
    return 'You' if who.pk == viewer_id else who.get_full_name() or who.username


def _lost(turns, why: dict) -> str:
    """Why a chat's Chrome extension build failed, as "Build failed: why"; '' when it did not."""
    found = next((why[t.id] for t in turns if t.id in why), None)
    return '' if found is None else agent_usage.build_outcome(found)


def sessions(agent: Agent, q: str = '', viewer_id: int | None = None, *, actor) -> list[dict]:
    """Its chats as `actor` may see them: a turn that used a connection they may not use is
    neither searched nor shown past its prompt (`agents_seen`)."""
    from .agents_seen import hidden

    turns = list(
        agent.turns.select_related('sent_by')
        .order_by('id')
        .annotate(tools=Count('steps', filter=Q(steps__kind='tool_call')))
    )
    closed = hidden(actor, turns)
    chats: dict = {}
    for t in turns:
        chats.setdefault(t.session, []).append(t)
    lost = agent_usage.failed_builds([t.id for ts in chats.values() for t in ts])
    titles, needle, out = agent.titles or {}, q.strip().lower(), []
    for session, ts in chats.items():
        first, last, title = ts[0], ts[-1], titles.get(str(session), '')
        shown, match = title or agents_slack_read.title(first), ''
        if needle:
            # As the list shows it first; else the one line that has the word, wherever it is.
            texts = (x for t in ts for x in (t.prompt, '' if t.id in closed else t.final_text))
            lines = (line.strip() for text in texts for line in text.split('\n'))
            match = next((x for x in chain([shown], lines) if needle in x.lower()), '')
            if not match:
                continue
        out.append({'session': session, 'title': shown, 'renamed': bool(title), 'turns': len(ts),
                    'source': first.source, 'origin': first.origin, 'by': _by(first, viewer_id),
                    'trigger_id': first.trigger_id, 'status': last.status,
                    'waiting': last.waiting, 'build_failed': _lost(ts, lost),
                    'steps': last.tools, 'hidden_by': closed.get(last.id, []),
                    'answer': '' if last.id in closed else last.final_text,
                    'error': None if last.id in closed else last.error,
                    'started_at': _iso(first.started_at),
                    'last_at': _iso(last.ended_at or last.started_at), 'match': match})  # fmt: skip
    return sorted(out, key=lambda c: c['last_at'], reverse=True)
