"""The desktop's links to the person's hosted workspaces: one per workspace they are signed in
to, each with the team pass that lets local work of THAT workspace spend its team keys through
the hosted model proxy, and which one is active -- the one the page shows. Work of every linked
workspace runs here (`this_computer`); the active one is only what is viewed.

The app pushes them (`POST /host/team-pass/`, `api/local_host.py`) on sign-in, on a switch, on
a refresh and when it goes offline. It is held in this process's memory only: the desktop
backend is one worker (`config/gunicorn_desktop.py`), so the pass is never at rest. A worker
that starts -- the app's restart, or the master replacing one under a running app -- holds
nothing and answers as signed out until the app pushes again, which it does on reading the
worker's boot in the log and on every refresh; the push's answer says what was held before
(`api/local_host.py`). The pass is a bearer token: it is never answered back and never logged.
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime

from django.utils import timezone

from llm_core.providers import base as relays

logger = logging.getLogger('varic.devtools.team_link')

_VERSION = re.compile(r'/v1(beta)?$')


@dataclass(frozen=True)
class Link:
    workspace_id: int
    workspace_name: str
    reason: str = ''
    token: str | None = None
    vendors: tuple[str, ...] = ()
    base_urls: dict = field(default_factory=dict)
    expires_at: datetime | None = None
    #: The team model server's listing (`team_pass.LISTING`), {} when it has none.
    server: dict = field(default_factory=dict)
    #: The team's default harness (`team_pass.harness_row`), {} when it has none.
    harness: dict = field(default_factory=dict)
    #: The team's GitHub as chat may read it (`team_github.listing`), {} when it has none.
    github: dict = field(default_factory=dict)
    #: The team's databases as chat and agents may query them (`team_databases.listing`).
    databases: dict = field(default_factory=dict)
    #: Where chat lists and reads the team's projects (`team_projects.listing`), {} for none.
    projects: dict = field(default_factory=dict)
    #: Where chat and agents search the web (`team_web.listing`), {} for none.
    web: dict = field(default_factory=dict)

    def base_url(self, vendor: str) -> str:
        return self.base_urls.get(vendor, '')

    def root(self, vendor: str) -> str:
        """The address `llm_core` dials for `vendor`: it adds the API version itself, so the
        SDK-style version the CLIs need (`/v1`, Google's `/v1beta`) is dropped."""
        return _VERSION.sub('', self.base_url(vendor))


_links: dict[int, Link] = {}
_active: int | None = None
NOT_MEMBER = 'not_member'


def _link(workspace: dict, team_pass: dict | None, reason: str) -> Link:
    p = team_pass or {}
    return Link(
        workspace_id=workspace['id'],
        workspace_name=workspace['name'],
        reason='' if team_pass else reason,
        token=p.get('token'),
        vendors=tuple(p.get('vendors', ())),
        base_urls=dict(p.get('base_urls', {})),
        expires_at=p.get('expires_at'),
        server=dict(p.get('server') or {}),
        harness=dict(p.get('harness') or {}),
        github=dict(p.get('github') or {}),
        databases=dict(p.get('databases') or {}),
        projects=dict(p.get('projects') or {}),
        web=dict(p.get('web') or {}),
    )


def push(workspace: dict | None, team_pass: dict | None, reason: str, others=()) -> dict:
    """Hold what the app pushed: the active workspace and its pass, and `others` -- the other
    workspaces the person is signed in to, each {workspace, pass, reason}. No workspace means
    signed out: nothing is held. Returns {id: name} of the workspaces whose work may no longer
    run here (left, removed, signed out), for `this_computer.stop`."""
    global _links, _active
    was = {i: link.workspace_name for i, link in _links.items() if link.reason != NOT_MEMBER}
    if workspace is None:
        _links, _active = {}, None
        relays.allow_relays({})
        logger.info('team links cleared (%s)', reason or 'signed_out')
        return was
    held = [_link(o['workspace'], o.get('pass'), o.get('reason', '')) for o in others]
    held.append(_link(workspace, team_pass, reason))
    _links, _active = {link.workspace_id: link for link in held}, workspace['id']
    relays.allow_relays({v: link.root(v) for link in held for v in link.vendors})
    for link in held:
        logger.info(
            'team link: workspace %s%s, pass %s, vendors %s',
            link.workspace_id,
            ' (active)' if link.workspace_id == _active else '',
            'held' if link.token else f'none ({link.reason})',
            ','.join(link.vendors) or '-',
        )
    return {i: name for i, name in was.items() if i not in member_ids()}


def of(workspace_id: int | None) -> Link | None:
    """That workspace's link, with its pass only while the pass is live."""
    link = _links.get(workspace_id)
    if link is None or link.token is None or link.expires_at > timezone.now():
        return link
    return Link(link.workspace_id, link.workspace_name, reason='expired')


def current() -> Link | None:
    """The active workspace's link: the one the page shows."""
    return of(_active)


def member_ids() -> set[int]:
    """The workspaces whose work runs here: every one the person is signed in to and still in."""
    return {i for i, link in _links.items() if link.reason != NOT_MEMBER}


def holding(token: str) -> Link | None:
    """The live link whose pass is `token`, or None."""
    found = next((i for i, link in _links.items() if link.token == token), None)
    live = of(found)
    return live if live is not None and live.token else None


def forget() -> None:
    push(None, None, 'signed_out')
