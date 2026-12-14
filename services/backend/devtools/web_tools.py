"""The web tools a chat turn or an agent's turn gets on THIS plane: one `llm_core.web.Web`,
with the search that reaches from here.

Where search comes from, in order: this server's own SearXNG (`VARIC_SEARXNG_URL`: hosted, or a
desktop someone pointed at one); else, on the desktop, the Varic server it is signed in to, on
the team pass (`team_web.TeamSearch`); else none, and the tool says why in one line. Reading a
page needs nothing: `web_fetch` reads from this process wherever it runs.
"""

from __future__ import annotations

import functools

from django.conf import settings

from llm_core import budget
from llm_core.web import Web, searx

NOT_SIGNED_IN = (
    'web search goes through your Varic server, and this computer is not signed in to one, '
    'is offline, or the server has no search'
)
NOT_HERE = 'web search is not set up on this server'


def searcher(project=None, agent=None):
    """`(search callable, '')`, or `(None, why)` when this work has no search."""
    from . import local_box, team_web
    from .credresolve.team import team_web as link_web

    if settings.VARIC_SEARXNG_URL:
        return functools.partial(searx.search, settings.VARIC_SEARXNG_URL), ''
    if not local_box.on_this_computer():
        return None, NOT_HERE
    got = link_web(project, agent)
    if got.get('search_url'):
        return team_web.TeamSearch(got['search_url'], got['token'], got['workspace']), ''
    return None, NOT_SIGNED_IN


def make(project=None, agent=None, window=None, limits=True) -> Web:
    """One turn's web tools, pages cut to this model's share of its window."""
    search, why = searcher(project, agent)
    return Web(search, page_chars=budget.page_chars(window), no_search=why, limits=limits)
