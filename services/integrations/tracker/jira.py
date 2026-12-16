"""Jira Cloud, through Atlassian's official remote MCP server (preset `atlassian`).

Tool names from Atlassian's "Supported tools" reference
(https://support.atlassian.com/atlassian-rovo-mcp-server/docs/supported-tools/, read
2026-12-15): `getAccessibleAtlassianResources` ("required first call … every tool call needs
a cloudId"), `getJiraIssue`, `createJiraIssue`, and `addOrEditJiraIssueComment` (v2), which
v1 servers ship as `addCommentToJiraIssue`. The reference lists no parameters; the names
below are the servers' `tools/list` schema, and `mcp_link.pick` drops any a server no longer
declares. Deliberately unused: `searchJiraIssuesUsingJql`, `transitionJiraIssue`, `editJiraIssue`.

Where new tickets go (`scopes`) is the projects list, `listJiraProjects` (v1 servers:
`getVisibleJiraProjects`), sent the site's `cloudId` and a page size — never its text filter —
and followed page by page while it says there is more. A site whose listing fails is skipped.
A new ticket's type comes from `listJiraProjectIssueTypesMetadata` (v1:
`getJiraProjectIssueTypesMetadata`): `Task` when the project has it, else its first type that
is not a subtask. Both v2 names are on the same reference but NOT "Primary" ("Tools marked as
`Primary` are visible directly to agents"): the plain `/v2/mcp` endpoint defers them, and the
reference's switch for them is "the `https://mcp.atlassian.com/v2/mcp?tools=all` MCP endpoint".
So a tool the session does not list is called on the same address with `?tools=all`; that
failing too, the listing is None (the dialog asks) and the type falls back to `Task`.
Renames per https://github.com/atlassian/atlassian-mcp-server/tree/main/skills (read 2026-12-16).
"""

import time

from .base import Issue, Scope, Tracker, TrackerError, with_footer
from .mcp_link import TIMEOUT, McpLink

_CHILD_OF = {'epic': 'Task', 'story': 'Subtask'}
_PROJECTS = ('listJiraProjects', 'getVisibleJiraProjects')
_TYPES = ('listJiraProjectIssueTypesMetadata', 'getJiraProjectIssueTypesMetadata')
_KIND = 'Task'
#: The query that lists Atlassian's deferred (not "Primary") tools.
_ALL_TOOLS = 'tools=all'
_PAGE, _PAGES = 50, 5


def _split(scope: str) -> tuple[str, str]:
    """`acme/UF` → ('acme', 'UF'); a bare project key names no site."""
    site, _, key = (scope or '').rpartition('/')
    return site.strip().lower(), key.strip()


def _data(reply):
    """The server wraps its answers as `{"data": …}` (seen 2026-12-15); older ones did not."""
    return reply['data'] if isinstance(reply, dict) and 'data' in reply else reply


def _sites(reply) -> list:
    """`getAccessibleAtlassianResources`: a list, or `{"data": {"resources": [...]}}`, each site
    carrying its id as `cloudId` (or `id`), normalised to `id`."""
    reply = _data(reply)
    if isinstance(reply, dict):
        reply = reply.get('resources')
    if not isinstance(reply, list):
        return []
    return [{**s, 'id': s.get('cloudId') or s.get('id')} for s in reply if isinstance(s, dict)]


def _host(site) -> str:
    """`https://acme.atlassian.net` → `acme`: how a scope names a site."""
    return str(site.get('url') or '').split('//')[-1].split('.')[0].lower()


def _all_sites(link) -> list:
    sites = [s for s in _sites(link.call(('getAccessibleAtlassianResources',), {})) if s['id']]
    if not sites:
        raise TrackerError('This Atlassian sign-in reaches no Jira site.')
    return sites


def _site(link) -> dict:
    """The Jira site the workspace's scope names (`acme/UF`: the site whose name or address is
    `acme`); a bare key names none, so the sign-in's first site — the only one, for most."""
    sites = _all_sites(link)
    want = _split(getattr(link, 'scope', ''))[0]
    for site in sites if want else ():
        if want in (str(site.get('name') or '').lower(), _host(site)):
            return site
    if want:
        raise TrackerError(f'This Atlassian sign-in reaches no Jira site named {want}.')
    return sites[0]


def _issue(site, data) -> Issue:
    data = _data(data)
    if not isinstance(data, dict) or not data.get('key'):
        raise TrackerError(f'Jira answered without a ticket key: {str(data)[:200]}')
    fields = data.get('fields') or {}
    kind = (fields.get('issuetype') or {}).get('name') or ''
    child = _CHILD_OF.get(kind.lower(), '')
    return Issue(
        key=data['key'],
        title=fields.get('summary') or '',
        url=f'{site.get("url", "").rstrip("/")}/browse/{data["key"]}' if site.get('url') else '',
        kind=kind,
        takes_children=bool(child),
        child_kind=child,
    )


def get(link, key):
    site = _site(link)
    # The default `compact` view leaves out the type, and `fields` takes custom fields only:
    # without `evidence` an epic reads as a plain ticket (seen 2026-12-15).
    args = {'cloudId': site['id'], 'issueIdOrKey': key, 'view': 'evidence'}
    return _issue(site, link.call(('getJiraIssue',), args))


def _listed(reply, *names) -> list:
    """The rows of a listing: a list, or the first of `names` a `{…}` answer carries."""
    reply = _data(reply)
    if isinstance(reply, dict):
        reply = next((reply[n] for n in names if isinstance(reply.get(n), list)), [])
    return [r for r in reply if isinstance(r, dict)] if isinstance(reply, list) else []


def _deferred(link, names, args):
    """`names` on this session, else on the server's all-tools address."""
    if not any(n in link.tools() for n in names):
        link = link.widened(_ALL_TOOLS)
    return link.call(names, args)


def _projects(link, site) -> list:
    """Every project of one site: pages of `_PAGE`, followed while the answer says there is
    more and one adds a new key — at most `_PAGES`, none begun past half the link's timeout."""
    rows, seen, args = [], set(), {'cloudId': site['id'], 'maxResults': _PAGE}
    stop = time.monotonic() + link.timeout / 2
    for _ in range(_PAGES):
        reply = _data(_deferred(link, _PROJECTS, args))
        page = [p for p in _listed(reply, 'values', 'projects') if p.get('key')]
        fresh = [p for p in page if p['key'] not in seen]
        rows += fresh
        seen.update(p['key'] for p in fresh)
        more = reply if isinstance(reply, dict) else {}
        token = more.get('nextPageToken') or more.get('cursor')
        if not fresh or not (token or more.get('isLast') is False or more.get('nextPage')):
            break
        if time.monotonic() > stop:
            break
        args = {'cloudId': site['id'], 'maxResults': _PAGE, 'startAt': len(rows)}
        if token:
            args.update(nextPageToken=token, cursor=token)
    return rows


def scopes(link):
    """Every project the sign-in sees: `KEY`, or `site/KEY` when a bare key would not name its
    site — projects on several sites, or on one that is not the first. A site whose listing
    fails is skipped; every site failing is the error."""
    sites, found, error = _all_sites(link), [], None
    for site in sites:
        try:
            found += [(site, p) for p in _projects(link, site)]
        except TrackerError as exc:
            error = exc
    if error is not None and not found:
        raise error
    bare = {s['id'] for s, _ in found} <= {sites[0]['id']}
    return [
        Scope(p['key'] if bare else f'{_host(site) or site.get("name")}/{p["key"]}',
              p['key'], p.get('name') or '')
        for site, p in found
    ]  # fmt: skip


def scope_name(scope: str) -> str:
    site, key = _split(scope)
    return f'{key} · {site}' if site else key


def _kind(link, site, project) -> str:
    """`Task` if the project has it, else its first type that is not a subtask; `Task` when
    the server cannot say."""
    try:
        reply = _deferred(link, _TYPES, {'cloudId': site['id'], 'projectIdOrKey': project})
    except TrackerError:
        return _KIND
    kinds = [t for t in _listed(reply, 'issueTypes', 'values') if not t.get('subtask')]
    names = [str(t.get('name') or '') for t in kinds if t.get('name')]
    return next((n for n in names if n.lower() == _KIND.lower()), names[0] if names else _KIND)


def _create(link, args):
    site = _site(link)
    if not args.get('issueType'):
        args = {**args, 'issueType': _kind(link, site, args['projectKey'])}
    made = _data(link.call(('createJiraIssue',), {'cloudId': site['id'], **args}))
    if not isinstance(made, dict):
        raise TrackerError(f'Jira answered without a ticket key: {str(made)[:200]}')
    fields = {'summary': args['summary'], 'issuetype': {'name': args['issueType']}}
    return _issue(site, {**made, 'fields': fields})


def create(link, scope, kind, title, body):
    return _create(link, {'projectKey': _split(scope)[1], 'issueType': kind,
                          'summary': title, 'description': with_footer(body)})  # fmt: skip


def create_child(link, parent, title, body):
    project = parent.key.rsplit('-', 1)[0]
    return _create(link, {'projectKey': project, 'issueType': parent.child_kind or 'Task',
                          'parent': parent.key, 'summary': title,
                          'description': with_footer(body)})  # fmt: skip


def comment(link, key, body):
    site = _site(link)
    link.call(('addOrEditJiraIssueComment', 'addCommentToJiraIssue'),
              {'cloudId': site['id'], 'issueIdOrKey': key, 'commentBody': body})  # fmt: skip


TRACKER = Tracker(
    id='jira',
    name='Jira',
    noun='Jira ticket',
    needs='mcp',
    preset='atlassian',
    scope_label='Jira project key',
    scope_help='The key at the front of its tickets, like PROJ in PROJ-123 (acme/PROJ when your '
    'sign-in reaches several Jira sites).',
    link=lambda creds, scope, timeout=TIMEOUT: McpLink(creds['source'], timeout, scope),
    get=get,
    create=create,
    create_child=create_child,
    comment=comment,
    scopes=scopes,
    scope_name=scope_name,
)
