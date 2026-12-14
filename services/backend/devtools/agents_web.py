"""An agent's Web switch: `web_search` and `web_fetch` (`llm_core.web`), run here by Varic for
the agent's turn, never by the harness. Off by default, and only with Internet access on: an
agent that may not reach the internet does not read it through Varic either.

The 20-a-turn limits are counted on the turn's row (`AgentTurn.source_guard['web']`) under its
row lock: each call is its own request, so a count in this process's memory would be one call
long.
"""

from __future__ import annotations

from django.db import transaction

from core import release
from llm_core import budget
from llm_core import web as llm_web

from . import web_tools
from .models import AgentTurn

NAME = 'web'
OFF = 'Web is off for this agent: turn it on in the agent’s settings to search and read the web.'
NO_INTERNET = (
    'Web needs Internet access, which is off for this agent: turn both on in the agent’s '
    'settings to search and read the web.'
)
CAPS = {llm_web.SEARCH: llm_web.SEARCHES_PER_TURN, llm_web.FETCH: llm_web.FETCHES_PER_TURN}
_KEY = {llm_web.SEARCH: 'search', llm_web.FETCH: 'fetch'}
# The first release whose box knows the `web` tool group (agents_core.varic_tools.GROUPS): an
# older box raises KeyError on it. 1.0.13 is the release this ships after.
WEB_SINCE = release.parse('1.0.14')


def enabled(agent) -> bool:
    return agent.network and NAME in agent.tools


def box_knows(box) -> bool:
    """This computer, no box, or a dev build (no version) know the group; else by release."""
    if box is None or box.this_computer:
        return True
    got = release.parse(box.agent_version)
    return got is None or got >= WEB_SINCE


def _count(turn, name) -> None:
    """Counts the call on the turn's row, or raises the limit's sentence."""
    with transaction.atomic():
        row = AgentTurn.objects.select_for_update().only('source_guard').get(pk=turn.pk)
        state = dict(row.source_guard or {})
        used = dict(state.get(NAME) or {})
        if used.get(_KEY[name], 0) >= CAPS[name]:
            what = 'web searches' if name == llm_web.SEARCH else 'web pages'
            raise ValueError(f'You have used all {CAPS[name]} {what} for this turn.')
        used[_KEY[name]] = used.get(_KEY[name], 0) + 1
        AgentTurn.objects.filter(pk=turn.pk).update(source_guard={**state, NAME: used})


def tool(turn, name, args) -> str:
    """One web call for `turn`'s agent. -> what the model reads."""
    agent = turn.agent
    if NAME not in agent.tools:
        raise ValueError(OFF)
    if not agent.network:
        raise ValueError(NO_INTERNET)
    _count(turn, name)
    web = web_tools.make(
        agent.project, agent=agent, window=budget.window_for(agent.model), limits=False
    )
    text, _ = web.run(name, args)
    return text
