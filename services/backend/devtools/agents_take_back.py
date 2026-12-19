"""Taking back a new agent nobody worked on (R869), judged and deleted in one step: an agent with
anything on it, or not as it was made, stays."""

from __future__ import annotations

from django.db import transaction

from . import agents
from .models import Agent, AgentTrigger

#: Every setting, and where it lives: what `as_made` must hold, each the same as now.
AS_MADE = (*agents.EDITABLE, 'project_id', 'workspace_id', 'box_id', 'workdir', 'template', 'session')  # fmt: skip


def take_back(agent: Agent, as_made: dict) -> bool:
    """Delete it if it is still `as_made` (`agents.agent_out` of when it was made) and empty. The
    row's lock holds off a new chat, trigger or memory until it is settled."""
    with transaction.atomic():
        row = Agent.objects.select_for_update().filter(pk=agent.pk).first()
        if row is None or _used(row) or _changed(row, as_made):
            return False
        row.delete()
    return True


def _changed(row: Agent, as_made: dict) -> bool:
    now = agents.agent_out(row)
    return any(k not in as_made or as_made[k] != now[k] for k in AS_MADE)


def _used(row: Agent) -> bool:
    if row.template or row.titles or row.memory or row.memory_pending:
        return True
    if any(made.exists() for made in (row.turns, row.events, row.usage_rows, row.triggers)):
        return True
    routers = AgentTrigger.objects.filter(kind='router', agent__workspace_id=row.workspace_id)
    return any(
        r.get('agent_id') == row.pk
        for config in routers.values_list('config', flat=True)
        for r in config.get('routes') or []
    )
