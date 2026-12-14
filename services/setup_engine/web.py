"""`read_url`: the setup agent reads a page the person pointed it at.

"The docs are at this URL", "follow this blog post" -- the person's words outrank the repo, so
the agent needs to read what they link. It runs HERE, in the agent's own process (the box's host
agent, or the laptop), never inside the cage, and never as a `curl` the classifier would have to
judge.

The fetching itself -- private addresses refused, connections pinned, redirects re-screened --
is `setup_core.webread`, shared with AI Chat and Varic Agents.
"""

from __future__ import annotations

import functools

from setup_core import webread
from setup_core.webread import MAX_CHARS, Refused, html_text, vetted  # noqa: F401

READ_URL_TOOL = {
    'name': 'read_url',
    'description': (
        'Read a public web page (docs, a README on the web, a blog post the person linked) as '
        'text. GET only; private and internal addresses are refused. Use it for every URL the '
        'person gives you -- not curl.'
    ),
    'input_schema': {
        'type': 'object',
        'properties': {'url': {'type': 'string'}},
        'required': ['url'],
    },
}

read_url = functools.partial(webread.read_url, user_agent='varic-setup')


def tool(args: dict, emit) -> tuple[str, bool]:
    """The `read_url` tool: the page as text, and its row in the thread."""
    url = str((args or {}).get('url') or '').strip()
    text, is_error = read_url(url)
    step = f'read {url}'[:80]
    if is_error and text.startswith('varic refused'):
        emit({'event': 'step_refused', 'id': step, 'argv': ['read_url', url], 'why': text})
    else:
        emit({'event': 'step_finished', 'id': step, 'state': 'failed' if is_error else 'ok'})
    return text, is_error
