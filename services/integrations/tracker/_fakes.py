"""Fake links for tracker tests: an MCP server that answers by tool name, and GitHub's REST
API as an `httpx.MockTransport`. `_`-prefixed so the tracker scan skips it."""

import json

import httpx

from .github_link import GithubLink
from .mcp_link import call

SITE = {'cloudId': 'cloud-1', 'url': 'https://acme.atlassian.net', 'name': 'acme'}


class FakeMcpLink:
    """`tools` maps a tool name to `(properties, answer)`; `answer` is a value or a callable
    of the arguments. Every call lands in `calls` as `(tool, args)`."""

    def __init__(self, tools: dict):
        tools = {name: spec for name, spec in tools.items() if spec is not None}  # None: absent
        self._schemas = {
            name: {'name': name, 'input_schema': {'properties': dict.fromkeys(props, {})}}
            for name, (props, _a) in tools.items()
        }
        self._answers = {name: answer for name, (_p, answer) in tools.items()}
        self.calls = []
        self.timeout = 1.0
        self.scope = ''
        self._sync = self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def tools(self):
        return self._schemas

    def call(self, names, args=None, timeout=None, must=()):
        if args is None or not isinstance(names, str):  # the link's own API
            return call(self, names, args or {}, must)
        self.calls.append((names, args))
        answer = self._answers[names]
        answer = answer(args) if callable(answer) else answer
        if isinstance(answer, Exception):
            return str(answer), True
        return (answer if isinstance(answer, str) else json.dumps(answer)), False


def jira_server(**over):
    tools = {
        'getAccessibleAtlassianResources': ((), {'data': {'resources': [SITE]}}),
        'getJiraIssue': (
            ('cloudId', 'issueIdOrKey'),
            lambda a: {
                'key': a['issueIdOrKey'],
                'fields': {
                    'summary': f'Title of {a["issueIdOrKey"]}',
                    'issuetype': {'name': 'Task'},
                },
            },
        ),
        'createJiraIssue': (
            ('cloudId', 'projectKey', 'issueType', 'summary', 'description', 'parent'),
            {'id': '10001', 'key': 'UF-77'},
        ),
        'addOrEditJiraIssueComment': (('cloudId', 'issueIdOrKey', 'commentBody'), {'id': 'c1'}),
    }
    return FakeMcpLink({**tools, **over})


def linear_server(**over):
    tools = {
        'get_issue': (
            ('id',),
            lambda a: {
                'identifier': a['id'],
                'title': f'Title of {a["id"]}',
                'url': f'https://linear.app/acme/issue/{a["id"]}',
            },
        ),
        'save_issue': (
            ('team', 'title', 'description', 'parentId'),
            {'identifier': 'ENG-9', 'url': 'https://linear.app/acme/issue/ENG-9'},
        ),
        'save_comment': (('issueId', 'body'), {'id': 'c1'}),
    }
    return FakeMcpLink({**tools, **over})


class FakeGithub:
    """Routes `METHOD path` to `(status, body)`; records every request."""

    def __init__(self, routes):
        self.routes = routes
        self.seen = []

    def __call__(self, request):
        self.seen.append(request)
        status, body = self.routes.get(
            f'{request.method} {request.url.path}', (404, {'message': 'Not Found'})
        )
        return httpx.Response(status, json=body)

    def link(self, repo='acme/web'):
        return GithubLink('tok', repo, http=httpx.Client(transport=httpx.MockTransport(self)))
