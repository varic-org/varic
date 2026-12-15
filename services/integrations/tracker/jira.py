"""Jira Cloud, through Atlassian's official remote MCP server (preset `atlassian`).

Tool names from Atlassian's "Supported tools" reference
(https://support.atlassian.com/atlassian-rovo-mcp-server/docs/supported-tools/, read
2026-12-15): `getAccessibleAtlassianResources` ("required first call … every tool call needs
a cloudId"), `getJiraIssue`, `createJiraIssue`, and `addOrEditJiraIssueComment` (v2), which
v1 servers ship as `addCommentToJiraIssue`. The reference lists no parameters; the names
below are the servers' `tools/list` schema, and `mcp_link.pick` drops any a server no longer
declares. Deliberately unused: `searchJiraIssuesUsingJql`, `transitionJiraIssue`, `editJiraIssue`.
"""

from .base import Issue, Tracker, TrackerError, with_footer
from .mcp_link import TIMEOUT, McpLink

_CHILD_OF = {'epic': 'Task', 'story': 'Subtask'}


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


def _site(link) -> dict:
    """The Jira site the workspace's scope names (`acme/UF`: the site whose name or address is
    `acme`); a bare key names none, so the sign-in's first site — the only one, for most."""
    sites = [s for s in _sites(link.call(('getAccessibleAtlassianResources',), {})) if s['id']]
    if not sites:
        raise TrackerError('This Atlassian sign-in reaches no Jira site.')
    want = _split(getattr(link, 'scope', ''))[0]
    for site in sites if want else ():
        host = str(site.get('url') or '').split('//')[-1].split('.')[0].lower()
        if want in (str(site.get('name') or '').lower(), host):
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


def _create(link, args):
    site = _site(link)
    made = _data(link.call(('createJiraIssue',), {'cloudId': site['id'], **args}))
    if not isinstance(made, dict):
        raise TrackerError(f'Jira answered without a ticket key: {str(made)[:200]}')
    fields = {'summary': args['summary'], 'issuetype': {'name': args['issueType']}}
    return _issue(site, {**made, 'fields': fields})


def create(link, scope, kind, title, body):
    return _create(link, {'projectKey': _split(scope)[1], 'issueType': kind or 'Task',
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
)
