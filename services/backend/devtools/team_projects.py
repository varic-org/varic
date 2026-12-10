"""The team's cloud projects, read from a member's desktop: AI Chat on that computer lists them
beside its own projects and reads a ticked one's code on ITS box, through the Varic server.

Before this the desktop's chat listed this computer's projects only, so a person whose
projects all live on their team's server ticked nothing and read nothing (2026-12-09).

HOSTED HALF. `listing` rides the team pass (`team_pass.mint`): the two route addresses, never
a project, a box or a token. The routes are `boxlink/project_read.py`.

DESKTOP HALF. `rows` asks the list route with the pass; `TeamProject` is one row as
`chat_projects` handles a project; `TeamProjectReader` is its code reader -- `read`, `grep`,
`_head` and `offline`, as `box_code.BoxCodeReader` -- each call one POST to the read route.
Every failure is a sentence the model reads (`[unavailable] …` when the server or the box did
not answer, so `chat_budget` does not spend the cap on it), never an exception the turn dies on.
"""

from __future__ import annotations

from dataclasses import dataclass

import requests
from django.conf import settings

LIST_PATH = '/llm/projects'
READ_PATH = '/llm/project/read'
#: The id prefix a team project's row carries (`chat_projects.PREFIX` + this + its id).
TEAM = 'team-'
#: Seconds the list or one read waits for the Varic server: a box read's own wait and a margin.
WAIT = 15
#: Tests stand a fake `requests` session in for the Varic server here (desktop half).
SESSION = None


def listing() -> dict:
    """What the pass says of the team's projects: where to list them and where to read one."""
    root = settings.PUBLIC_APP_URL
    return {'list_url': f'{root}{LIST_PATH}', 'read_url': f'{root}{READ_PATH}'}


# ── the desktop half ─────────────────────────────────────────────────────────


@dataclass(frozen=True)
class TeamProject:
    """A cloud project of the team, as `chat_projects` labels, lists and reads it."""

    id: str  # `team-<id>`: never one of this computer's own project ids
    remote_id: int
    name: str
    github_repo: str
    online: bool
    server: str  # the workspace's name, for sentences
    read_url: str
    token: str
    execution_mode = 'cloud'


def _link(project=None):
    """`(link, listing)` of the pass this work may spend, or `(None, {})`."""
    from .credresolve.team import _link as live

    link = live(project)
    if link is None or not link.projects.get('list_url'):
        return None, {}
    return link, link.projects


def _session():
    return SESSION or requests.Session()


def rows(project=None) -> tuple[list[TeamProject], str]:
    """`(projects, unreached)`: the team's cloud projects this person may read, and the
    server's name when it did not answer ('' when it did, or when there is no team here)."""
    link, where = _link(project)
    if link is None:
        return [], ''
    server = link.workspace_name
    try:
        resp = _session().get(
            where['list_url'],
            headers={'Authorization': f'Bearer {link.token}'},
            timeout=WAIT,
            allow_redirects=False,
        )
        body = resp.json() if resp.status_code == 200 else {}
    except (requests.RequestException, ValueError):
        return [], server
    found = body.get('projects') if isinstance(body, dict) else None
    if not isinstance(found, list):
        return [], server
    out = []
    for r in found:
        if not isinstance(r, dict) or not isinstance(r.get('id'), int):
            continue
        out.append(
            TeamProject(
                id=f'{TEAM}{r["id"]}',
                remote_id=r['id'],
                name=str(r.get('name') or f'project {r["id"]}'),
                github_repo=str(r.get('repo') or ''),
                online=r.get('online') is not False,
                server=server,
                read_url=where.get('read_url') or '',
                token=link.token,
            )
        )
    return out, ''


class TeamProjectReader:
    """One team project's code, read through the Varic server. Holds the pass, never a box
    token. One reader per turn: the head is asked once."""

    def __init__(self, project: TeamProject, session=None):
        self.project = project
        self.box_name = f'{project.server}’s Varic server'
        self.session = session or _session()
        self._head_answer = None

    def _post(self, tool, args):
        """`(text, failed)`: what the server answered, or the sentence for why it did not."""
        p = self.project
        try:
            resp = self.session.post(
                p.read_url,
                json={'project': p.remote_id, 'tool': tool, 'args': args},
                headers={'Authorization': f'Bearer {p.token}'},
                timeout=WAIT,
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            return (
                f'[unavailable] Could not reach {self.box_name} ({type(exc).__name__}): this '
                'computer may be offline. Try once more.'
            ), True
        try:
            said = resp.json()
        except ValueError:
            said = {}
        said = said if isinstance(said, dict) else {}
        if resp.status_code == 200 and isinstance(said.get('text'), str):
            return said['text'], bool(said.get('is_error'))
        error = said.get('error') if isinstance(said.get('error'), dict) else {}
        words = str(error.get('message') or '').strip()
        status = resp.status_code
        if status == 401:
            return f'[unavailable] {self.box_name} refused this computer’s team pass: {words}', True
        if status == 404:
            return f'[error] {words or f"{p.name} is not a project you can read."}', True
        if status == 429:
            return (
                f'[unavailable] {self.box_name} is rate-limiting reads for you. Ask again in a minute.',
                True,
            )
        return (
            f'[unavailable] {self.box_name} could not read {p.name} (HTTP {status}). Try once more.',
            True,
        )

    @property
    def offline(self) -> bool:
        return not self.project.online

    def read(self, path):
        return self._post('read_file', {'path': path})[0]

    def grep(self, pattern, extension=None, path=None):
        args = {'pattern': pattern, 'extension': extension, 'path': path}
        return self._post('grep_code', {k: v for k, v in args.items() if v})[0]

    def prefetch(self, calls):
        """Each read is its own round-trip to the server; nothing to batch here."""

    def _head(self):
        """`({'sha': …}, '')`, or `({}, why)` -- asked once per reader."""
        if self._head_answer is None:
            text, failed = self._post('head', {})
            self._head_answer = (
                ({}, text or 'no head') if failed or not text else ({'sha': text}, '')
            )
        return self._head_answer

    def tree(self):
        return ''

    def architecture(self):
        return ''
