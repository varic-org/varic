"""Linear, through Linear's official remote MCP server (preset `linear`).

Server and auth from https://linear.app/docs/mcp (read 2026-12-15): `https://mcp.linear.app/mcp`,
OAuth 2.1 with dynamic client registration, or a Linear API key as a Bearer token. That page
names no tools; the names here are the server's `tools/list` as published catalogs show it —
`get_issue`, and `save_issue` / `save_comment`, which earlier servers shipped as
`create_issue` / `create_comment` — tried newest first by `mcp_link.pick`, which also drops
any argument a server no longer declares. Deliberately unused: every `list_*` search tool and
any status update.

Linear has no epics; an issue that already has sub-issues is the parent kind, and a child is
created under it with `parentId` — `IssueCreateInput.parentId`, "The identifier of the parent
issue", in Linear's published GraphQL schema (https://github.com/linear/linear, `packages/sdk`),
which takes an identifier like ENG-12. The child goes to the parent's team (its key's prefix).
"""

from .base import Issue, Tracker, with_footer
from .mcp_link import TIMEOUT, McpLink


def _issue(data) -> Issue:
    children = data.get('children')
    parent = bool(children.get('nodes') if isinstance(children, dict) else children)
    return Issue(key=data.get('identifier') or data.get('id') or '', title=data.get('title') or '',
                 url=data.get('url') or '', takes_children=parent)  # fmt: skip


def get(link, key):
    return _issue(link.call(('get_issue',), {'id': key}))


def create(link, scope, kind, title, body):
    made = link.call(('save_issue', 'create_issue'),
                     {'team': scope, 'title': title, 'description': with_footer(body)})  # fmt: skip
    return _issue({'title': title, **made})


def create_child(link, parent, title, body):
    made = link.call(('save_issue', 'create_issue'),
                     {'team': parent.key.rsplit('-', 1)[0], 'title': title,
                      'description': with_footer(body), 'parentId': parent.key},
                     must=('parentId',))  # fmt: skip
    return _issue({'title': title, **made})


def comment(link, key, body):
    link.call(('save_comment', 'create_comment'), {'issueId': key, 'body': body})


TRACKER = Tracker(
    id='linear',
    name='Linear',
    noun='Linear issue',
    needs='mcp',
    preset='linear',
    scope_label='Linear team',
    scope_help='The team new tickets go to, by name or key — like Engineering or ENG.',
    link=lambda creds, scope, timeout=TIMEOUT: McpLink(creds['source'], timeout, scope),
    get=get,
    create=create,
    create_child=create_child,
    comment=comment,
)
