"""The web tools a chat turn or an agent's turn gets on THIS plane: one `llm_core.web.Web`,
with this server's own SearXNG (`VARIC_SEARXNG_URL`) as its search, else none and the tool says
why in one line. Reading a page needs nothing: `web_fetch` reads from this process.
"""

from __future__ import annotations

import functools

from django.conf import settings

from llm_core import budget
from llm_core.web import Web, searx

NOT_HERE = 'web search is not set up here'


def searcher():
    """`(search callable, '')`, or `(None, why)` when there is no search."""
    if settings.VARIC_SEARXNG_URL:
        return functools.partial(searx.search, settings.VARIC_SEARXNG_URL), ''
    return None, NOT_HERE


def make(window=None, limits=True) -> Web:
    """One turn's web tools, pages cut to this model's share of its window."""
    search, why = searcher()
    return Web(search, page_chars=budget.page_chars(window), no_search=why, limits=limits)
