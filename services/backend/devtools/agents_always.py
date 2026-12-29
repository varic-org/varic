"""What an "always" answer to an approval card leaves on the agent: a channel it posts in, or a
rule."""

from __future__ import annotations

from django.db import transaction

from agents_core import posts
from agents_core import rules as agent_rules
from core import background

from .models import Agent


def save(step, decision) -> None:
    kinds = step.payload.get('kinds') or []
    if decision == 'allow' and (to := kinds and posts.of_kind(kinds[0])):
        from .tasks.agents import list_agent_channel

        # Slack or Teams is asked which channel it is: never inside this transaction.
        agent_id = step.turn.agent_id
        transaction.on_commit(lambda: background.submit(list_agent_channel, agent_id, *to))
        return
    new = agent_rules.from_card(step.payload, decision)
    if not new:
        return
    agent = Agent.objects.select_for_update().get(pk=step.turn.agent_id)
    rules = [*new, *(agent.rules or [])]
    try:
        agent_rules.validate(rules)
    except ValueError:
        return
    agent.rules = rules
    agent.save(update_fields=['rules', 'updated_at'])
