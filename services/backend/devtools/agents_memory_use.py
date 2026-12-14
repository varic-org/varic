"""How often an agent's runs used each of its skills, counted from what the runs did: a call of
the harness's Skill tool naming it, or any tool call that reads its SKILL.md."""

import json
import re
from collections import defaultdict

from django.db.models import Q

from .models import AgentStep

READ = re.compile(r'skills/(?:agent/)?(\w[\w.-]*)/SKILL\.md')


def skill_uses(agent) -> dict[str, set[int]]:
    """{skill folder or name: the runs that used it}."""
    runs = defaultdict(set)
    calls = AgentStep.objects.filter(turn__agent=agent, kind='tool_call').filter(
        Q(name__iexact='skill') | Q(payload__icontains='SKILL.md')
    )
    for turn, name, payload in calls.values_list('turn_id', 'name', 'payload'):
        args = (payload or {}).get('args') or {}
        named = isinstance(args, dict) and name.lower() == 'skill' and args.get('skill')
        found = {str(named)} if named else set(READ.findall(json.dumps(args)))
        for skill in found:
            runs[skill].add(turn)
    return runs
