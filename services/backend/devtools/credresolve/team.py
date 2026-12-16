"""The last step on the desktop: a hosted workspace's team keys, spent through its model proxy
on that workspace's team pass (`team_link`), never the keys themselves.

Only where the app holds passes (`VARIC_HOST_TOKEN`: the desktop profile), only while the pass
is live, and only the pass of the workspace the work is for: a local project or a just-me
agent spends its own tag's pass, whichever workspace is viewed, so Org B is never billed for
Org A's work. Other work with no project (the landing chat) spends the pass of the workspace it
runs for (`this_computer.tag`).
"""

from django.conf import settings

TEAM = 'team'
ENDPOINT = 'endpoint'


def _desktop() -> bool:
    return bool(getattr(settings, 'VARIC_HOST_TOKEN', ''))


def _of(project=None, agent=None):
    """The link of the workspace this work is for: `project`'s, else `agent`'s (work with no
    project), else the one it runs for. An owner with no workspace tag has no team pass."""
    from .. import team_link, this_computer

    owner = project if project is not None else agent
    tag = getattr(owner, 'cloud_workspace_id', None) if owner is not None else this_computer.tag()
    return team_link.of(tag)


def _link(project=None, agent=None):
    """The live link when this work may spend it."""
    if not _desktop():
        return None
    link = _of(project, agent)
    return link if link is not None and link.token is not None else None


def team_layer(project=None, agent=None) -> dict[str, str]:
    """{vendor: pass token} for every vendor the pass carries a team key for."""
    link = _link(project, agent)
    if link is None:
        return {}
    return {vendor: link.token for vendor in link.vendors if vendor != ENDPOINT}


def team_server(project=None, agent=None) -> dict:
    """The team's model server, at the proxy, in `server_for`'s shape -- its models and Test
    results as the pass carried them (`team_pass.LISTING`); {} when none."""
    link = _link(project, agent)
    if link is None or ENDPOINT not in link.vendors:
        return {}
    return {**link.server, 'base_url': link.base_url(ENDPOINT), 'auth_token': link.token}


def team_harness(project=None, agent=None) -> dict:
    """The team's default harness as the pass carried it (`team_pass.harness_row`); {} for none."""
    link = _link(project, agent)
    return dict(link.harness) if link is not None else {}


def team_github(project=None, agent=None) -> dict:
    """The team's GitHub as the pass listed it (`team_github.listing`), with the pass that
    reads it and the workspace's name; {} for none."""
    link = _link(project, agent)
    if link is None or not link.github:
        return {}
    return {**link.github, 'token': link.token, 'workspace': link.workspace_name}


def team_databases(project=None, agent=None) -> dict:
    """The team's databases as the pass listed them (`team_databases.listing`), with the pass
    that queries them and the workspace's name; {} for none."""
    link = _link(project, agent)
    if link is None or not link.databases:
        return {}
    return {**link.databases, 'token': link.token, 'workspace': link.workspace_name}


def team_live(project=None, agent=None) -> bool:
    """Whether this work holds a live pass, so what the pass lists is known: without one
    (offline, expired, signed out) the team's lists are unknown, not empty."""
    return _link(project, agent) is not None


def team_web(project=None, agent=None) -> dict:
    """Where this work searches the web through its Varic server (`team_web.listing`), with the
    pass that opens it and the workspace's name; {} for none."""
    link = _link(project, agent)
    if link is None or not link.web:
        return {}
    return {**link.web, 'token': link.token, 'workspace': link.workspace_name}


def route_for(provider: str, key: str, *, root: bool = False) -> str:
    """The address `key` is spent at: the proxy's for the team pass, '' (the vendor's) else.
    `root`: the form `llm_core` dials, which adds the API version itself (`Link.root`)."""
    from .. import team_link

    link = team_link.holding(key) if _desktop() and key else None
    if link is None:
        return ''
    return link.root(provider) if root else link.base_url(provider)


def team_workspace() -> dict | None:
    """The hosted workspace the work at hand is for (the viewed one, on a page), {id, name};
    None off the desktop and signed out."""
    link = _of() if _desktop() else None
    return {'id': link.workspace_id, 'name': link.workspace_name} if link else None


def team_unreachable(owner=None) -> str:
    """The hosted workspace's name when this work -- `owner`'s, a project or an agent -- would
    have a team step but its pass is not live (offline, expired); '' otherwise."""
    if not _desktop():
        return ''
    link = _of(owner)
    return link.workspace_name if link is not None and link.token is None else ''


def anthropic_client(key: str):
    """The Anthropic client `key` is spent through: `llm_core` sends a pass to the proxy."""
    from llm_core import vendor_http

    return vendor_http.anthropic_client(key)
