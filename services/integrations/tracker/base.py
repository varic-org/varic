"""What a tracker states, and the two ways it is reached.

A `Tracker` is facts plus up to five operations. Each operation takes the LINK the tracker's
own `link` opened as its first argument — an MCP session (`mcp_link.McpLink`) or GitHub's
REST API (`github_link.GithubLink`) — so the plane resolves a credential and never learns a
vendor's tool names, paths or payloads.
"""

from collections.abc import Callable
from dataclasses import dataclass

OPS = ('get', 'create', 'create_child', 'comment', 'scopes')
#: How a tracker is connected: through an MCP connection made from `preset`, or the
#: workspace's GitHub connection.
NEEDS = ('mcp', 'github')
#: The footer on every issue Varic creates.
CREATED_BY = 'Created by Varic'


class TrackerError(Exception):
    """The tracker could not do it, as one sentence a person can read."""


@dataclass(frozen=True)
class Issue:
    key: str
    title: str = ''
    url: str = ''
    #: The tracker's own name for its type ('Epic', 'Story', 'Task'), '' when it has none.
    kind: str = ''
    #: Work goes UNDER it as a child (an epic or a story), not on it.
    takes_children: bool = False
    #: The type a child of it is created as ('Task' under an epic, 'Subtask' under a story).
    child_kind: str = ''


@dataclass(frozen=True)
class Scope:
    """A place new tickets may go (a Jira project). `value` is what the workspace stores."""

    value: str
    key: str
    name: str = ''


@dataclass(frozen=True)
class Tracker:
    id: str
    name: str
    #: What one of its tickets is called in a sentence: "Create a Jira ticket in UF".
    noun: str
    needs: str  # one of NEEDS
    #: The MCP preset whose connection reaches it ('' when `needs` is 'github').
    preset: str
    #: What the workspace's scope names, and how to find it.
    scope_label: str
    scope_help: str
    #: `link(credentials, scope)` → a context manager the operations run in. `credentials`
    #: is `{'source': <resolved MCP source>}` or `{'token': <GitHub token>}`.
    link: Callable
    get: Callable | None = None  # (link, key) -> Issue
    create: Callable | None = None  # (link, scope, kind, title, body) -> Issue
    create_child: Callable | None = None  # (link, parent: Issue, title, body) -> Issue
    comment: Callable | None = None  # (link, key, body) -> None
    #: The places new tickets may go — never a list of issues.
    scopes: Callable | None = None  # (link) -> list[Scope]
    #: How a person reads a stored scope (`acme/UF` → `UF · acme`).
    scope_name: Callable = lambda scope: scope  # noqa: E731

    def ops(self) -> tuple:
        return tuple(op for op in OPS if getattr(self, op) is not None)


def with_footer(body: str) -> str:
    body = (body or '').strip()
    return f'{body}\n\n—\n{CREATED_BY}' if body else CREATED_BY
