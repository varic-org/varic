"""Cards Auto never answers: what they grant outlives the one command, so a person says it.

A registry login hands the project's credential to a package tool (`registry`); setup in the
repository's own image builds that image on the box and is remembered for the project
(`repo_image`). Flipping to Auto answers the open cards it would have run (`Inbox.covered`);
these stay open for the person.
"""

from __future__ import annotations

from setup_core import registry

REPO_IMAGE = 'repo-image:'
NEVER_AUTO = (registry.PREFIX, REPO_IMAGE)
#: `origin` on a card Varic itself raised. An agent's command can grant as `repo-image:7`
#: (`env repo-image:7`), so a key alone never proves whose card it was.
VARIC = 'varic'


def never_auto(key) -> bool:
    return str(key or '').startswith(NEVER_AUTO)


def choice(value) -> str:
    """'yes' / 'no' for a plain yes or no, '' for anything else: one reading, box and server."""
    v = str(value or '').strip().lower()
    return v if v in ('yes', 'no') else ''


def repo_image_choice(ask: dict | None, pid, value) -> str:
    """What an answer to `ask` makes the project's repo-image choice, or '' (not that card)."""
    a = ask or {}
    if a.get('origin') != VARIC or a.get('kind') != 'permission':
        return ''
    return choice(value) if a.get('key') == f'{REPO_IMAGE}{pid}' else ''
