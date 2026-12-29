"""People an agent tags in Teams. It writes <@id>, as teams_find_user gives it; Teams notifies the
person only when the message names them in its `entities` as well as in its text."""

from __future__ import annotations

import html
import json
import re

from . import teams_graph as graph

TAG = re.compile(r'<@([\w:.-]+)>')


def _people(conn, conversation: str) -> dict[str, str]:
    """{id: name} of who can be tagged there: a channel's team, or the chat's own people."""
    place = conversation.split(';', 1)[0]
    where = graph.team_of(conn, place) or place
    return {p['id']: p['name'] for p in graph.members(conn, where) if p['id'] and p['name']}


def resolve(conn, conversation: str, text: str) -> tuple[str, list[dict], list[str]]:
    """`text` as Teams takes it, its mentions, and the ids of nobody who is there."""
    if not TAG.search(text):
        return text, [], []
    people, found, missing = _people(conn, conversation), {}, []

    def swap(m):
        if m[1] not in people:
            missing.append(m[1])
            return 'someone'
        shown = f'<at>{html.escape(people[m[1]], quote=False)}</at>'
        found[m[1]] = {'type': 'mention', 'text': shown,
                       'mentioned': {'id': m[1], 'name': people[m[1]]}}  # fmt: skip
        return shown

    return TAG.sub(swap, text), list(found.values()), missing


def attach(activity: dict, mentions: list[dict]) -> dict:
    """`activity` with the mentions its own text or table names."""
    said = json.dumps(activity, ensure_ascii=False)
    here = [m for m in mentions if json.dumps(m['text'], ensure_ascii=False)[1:-1] in said]
    if not here:
        return activity
    if 'attachments' not in activity:
        return {**activity, 'entities': here}
    cards = [{**a, 'content': {**a['content'], 'msteams': {'entities': here}}}
             for a in activity['attachments']]  # fmt: skip
    return {**activity, 'attachments': cards}
