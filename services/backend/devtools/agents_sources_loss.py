"""A builder who loses a source loses it for every agent they built: a run nobody asks for uses
their access (`agents_sources.run_as`), so the source is unticked rather than left to fail.

Read what each builder holds (`held`) before a change, make the change, then `settle`: whatever
a builder can no longer use is unticked from their agents, and who lost what is returned."""

from __future__ import annotations

from .agents_sources import _place_rows, _setting, _there
from .connection_scope import usable_ids
from .models import Agent


def held(workspace_id: int, *, connection_ids=None, builder_id=None) -> dict:
    """`{agent: {connection ids}}` for each agent here with a builder (`builder_id`'s only, when
    given): the sources it ticks, among `connection_ids` when given, that its builder may use."""
    found = Agent.objects.filter(workspace_id=workspace_id, created_by__isnull=False)
    if builder_id is not None:
        found = found.filter(created_by_id=builder_id)
    out = {}
    for agent in found.select_related('created_by', 'project', 'workspace').order_by('name', 'id'):
        ids = _setting(agent)[0]
        ticked = _there(_place_rows(agent.project, agent.workspace)) if ids is None else ids
        ticked = {int(i) for i in ticked if i.isdigit()}
        if connection_ids is not None:
            ticked &= set(connection_ids)
        if ticked and (mine := usable_ids(agent.created_by, ticked)):
            out[agent] = mine
    return out


def settle(before: dict) -> list[dict]:
    """Untick from each agent in `before` (`held`) what its builder can no longer use. Who lost
    what: `[{user_id, name, agents: [{id, name}]}]`, by name."""
    lost = {}
    for agent, ids in before.items():
        if gone := ids - usable_ids(agent.created_by, ids):
            untick(agent, gone)
            lost.setdefault(agent.created_by, []).append(agent)
    people = sorted(lost, key=lambda u: ((u.get_full_name() or u.username).casefold(), u.pk))
    return [{'user_id': u.pk, 'name': u.get_full_name() or u.username,
             'agents': [{'id': a.pk, 'name': a.name} for a in lost[u]]} for u in people]  # fmt: skip


def untick(agent, gone) -> None:
    """`gone` (connection ids) off the agent's sources; "every source" becomes the list of the
    rest, so none comes back. Read again under its row lock, so a save of its sources at the
    same time is neither lost nor undoes this."""
    agent = (Agent.objects.select_for_update(of=('self',)).select_related('project', 'workspace')
             .get(pk=agent.pk))  # fmt: skip
    ids, change = _setting(agent)
    if ids is None:
        ids = _there(_place_rows(agent.project, agent.workspace))
    gone = {str(i) for i in gone}
    agent.sources = {'ids': sorted(ids - gone), 'change': sorted(change - gone)}
    agent.save(update_fields=['sources', 'updated_at'])
