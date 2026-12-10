"""Other projects as a chat turn's sources: their code, read where Varic already has it.

A question about code in ANOTHER of the workspace's repositories used to have one road —
the connected GitHub account's code search: rate-limited, substring-matched, org-wide, and
a turn could spend its whole cap on it and find nothing (2026-12-08). When that repository
is already a Varic project, its checkout is on a box (or, in the desktop app, this
computer), and the same `box_code` reader that reads the open project reads it — no
GitHub at all.

EVERY PROJECT IS ON UNTIL UNTICKED (2026-12-09, the owner's call). The composer's Sources
picker lists the workspace's other projects as `project-<id>` rows above the connections; a
send that says nothing (`sources` absent) reads every one whose box is online. Each ticked
project is a line in the prompt and a name the model may route a call to.

ON THE DESKTOP the team's cloud projects are rows too, `project-team-<id>`, read on their box
through the Varic server (`team_projects`). This computer never holds their code.

WHO MAY READ WHAT is `Project.access_q` — the rule every project route reads. A ticked id
the person cannot reach is a 400 naming it, before a conversation is minted, exactly like
a foreign connection id (`chat_sources.selection`).

`ChatCode` is the turn's reader: the open project's (`home`) for every call with no
`project` argument, which is every call a turn made before this existed.
"""

from __future__ import annotations

import logging

from ninja.errors import HttpError

from . import box_code

log = logging.getLogger('varic.devtools.chat_projects')

PREFIX = 'project-'

UNKNOWN_PROJECT = (
    'These are not projects you can read in this workspace: {ids}. Untick them in Sources.'
)

#: The argument both code tools gain when another project is ticked.
ARG_DESCRIPTION = (
    'Optional: read ANOTHER project ticked in Sources instead of this one — one of: {names}. '
    'Omit it to read this project.'
)
ARG_DESCRIPTION_REQUIRED = 'The project to read — one of: {names}.'


def split(requested):
    """`(project_ids, connection_ids)` off the send's `sources`. `None` stays `None` for both:
    every connection, and every project online."""
    if requested is None:
        return None, None
    projects, rest = [], []
    for item in requested:
        text = str(item).strip()
        if text.startswith(PREFIX):
            projects.append(text)
        else:
            rest.append(item)
    return projects, rest


def row_id(p) -> str:
    """The picker's id for a project: `project-<id>`, a team one's `project-team-<id>`."""
    return f'{PREFIX}{p.id}'


def listed(user, workspace, exclude=None):
    """`(projects, unreached)`: this workspace's readable projects, then -- on the desktop --
    the team's cloud ones (`team_projects.rows`), and the team server's name when it did not
    answer."""
    from . import team_projects

    own = list(readable(user, workspace, exclude))
    team, unreached = team_projects.rows(exclude)
    return [*own, *team], unreached


def online(p) -> bool:
    """Can this project's code be read now: its box answers (a team one, as its server said).
    Every turn asks it of every project by default, so a check that cannot be made reads as
    offline -- that project is left out -- and never fails the turn."""
    if hasattr(p, 'online'):
        return bool(p.online)
    try:
        return box_code.online(p.box)
    except Exception as exc:  # noqa: BLE001 -- the channel's failure is not the turn's
        log.warning('box check failed for project=%s: %s', p.id, exc)
        return False


def readable(user, workspace, exclude=None):
    """The workspace's projects this person may read in chat: reachable by them, not
    deleted (`access_q` carries soft delete), and with a checkout somewhere — a project
    with no box has no code to read."""
    from .models import Project

    rows = Project.objects.filter(Project.access_q(user), workspace=workspace, box__isnull=False)
    if exclude is not None:
        rows = rows.exclude(id=exclude.id)
    return rows.select_related('box').distinct().order_by('name', 'id')


def resolve(user, workspace, wanted, exclude=None):
    """The ticked projects, in order -- or a 400 naming every id that is not readable.
    `None` is every listed project that is online. A team project ticked while its server
    did not answer is left out (the turn still runs on the rest), never a 400."""
    if wanted is not None and not wanted:
        return []
    rows, unreached = listed(user, workspace, exclude)
    if wanted is None:
        return [p for p in rows if online(p)]
    have = {row_id(p): p for p in rows}
    team = f'{PREFIX}team-'
    missing = [w for w in wanted if w not in have and not (unreached and w.startswith(team))]
    if missing:
        raise HttpError(400, UNKNOWN_PROJECT.format(ids=', '.join(missing)))
    return [have[w] for w in dict.fromkeys(wanted) if w in have]


def ticked(user, workspace, project, requested):
    """`(ticked_projects, connection_ids)` for one send: the projects resolved (or a 400),
    and what is left for `chat_sources.selection`."""
    wanted, connection_ids = split(requested)
    return resolve(user, workspace, wanted, exclude=project), connection_ids


def reader(project, ticked_projects):
    """The turn's reader: the open project's box (none for the workspace chat), wrapped in a
    `ChatCode` when another project is ticked — and exactly as before when none is."""
    home = box_code.reader_for(project) if project is not None else box_code.NoBoxCodeReader()
    if not ticked_projects:
        return home
    taken = [project.name] if project is not None else []
    return ChatCode(home, labels(ticked_projects, taken))


def names(code) -> list:
    """The ticked projects' labels, [] for a plain reader."""
    return list(code.others) if isinstance(code, ChatCode) else []


def labels(projects, taken=()):
    """`{label: project}` — the name, or `name#id` where two collide or one is taken."""
    seen = {str(t) for t in taken}
    out = {}
    counts = {}
    for p in projects:
        counts[p.name] = counts.get(p.name, 0) + 1
    for p in projects:
        label = p.name if counts[p.name] == 1 and p.name not in seen else f'{p.name}#{p.id}'
        out[label] = p
    return out


def _reader_for(p):
    """A project's code reader: its box's, or a team project's through its server."""
    from . import team_projects

    if isinstance(p, team_projects.TeamProject):
        return team_projects.TeamProjectReader(p)
    return box_code.reader_for(p)


class ChatCode:
    """The turn's code reader across the open project and the ticked ones."""

    def __init__(self, home, others):
        self.home = home
        self.others = {label: _reader_for(p) for label, p in others.items()}
        self.projects = dict(others)
        self.read_from: set[str] = set()

    offline = property(lambda self: self.home.offline)
    box_name = property(lambda self: self.home.box_name)

    def tree(self):
        return self.home.tree()

    def architecture(self):
        return self.home.architecture()

    def _pick(self, project):
        if not project:
            return self.home, ''
        reader = self.others.get(str(project))
        if reader is None:
            have = ', '.join(self.others) or 'none'
            return None, f'[error] {project} is not a project ticked for this chat. Ticked: {have}.'
        self.read_from.add(str(project))
        return reader, ''

    def read(self, path, project=None):
        reader, err = self._pick(project)
        return err or reader.read(path)

    def grep(self, pattern, extension=None, path=None, project=None):
        reader, err = self._pick(project)
        return err or reader.grep(pattern, extension=extension, path=path)

    def prefetch(self, calls):
        """Each reader batches its own project's calls; the `project` key is routing, never
        part of what a box is asked."""
        groups: dict[str, list] = {}
        for name, tool_input in calls:
            key = str((tool_input or {}).get('project') or '')
            rest = {k: v for k, v in (tool_input or {}).items() if k != 'project'}
            groups.setdefault(key, []).append((name, rest))
        for key, group in groups.items():
            reader = self.home if not key else self.others.get(key)
            if reader is not None:
                reader.prefetch(group)

    def commit(self, label) -> str:
        """The short head a ticked project's reader is on, '' when it cannot say."""
        reader = self.others.get(label)
        head = getattr(reader, '_head', None)
        if head is None:
            return ''
        data, err = head()
        return '' if err else str((data or {}).get('sha') or '')[:7]

    def brief(self) -> str:
        """The prompt's lines for the ticked projects: names, repos, heads, the rule."""
        if not self.others:
            return ''
        lines = ['OTHER PROJECTS YOU CAN READ (ticked in Sources):']
        for label, project in self.projects.items():
            reader = self.others[label]
            if reader.offline:
                where = 'offline right now — its code cannot be read'
            else:
                sha = self.commit(label)
                where = f'at {sha}' if sha else 'checkout available'
            lines.append(f'- {label} — {project.github_repo or "no repository"} ({where})')
        lines.append(
            'Read them with read_file / grep_code and `project` set to the name. Search these '
            'BEFORE any connected source such as GitHub: they are the same code, read directly. '
            'Use GitHub only for a repository not listed here.'
        )
        return '\n'.join(lines)

    def account(self) -> list:
        """The done frame's `projects`: what this turn read, and at which commit."""
        return [{'name': label, 'commit': self.commit(label)} for label in sorted(self.read_from)]


def account(code, opening):
    """The done frame's `sources` with the other projects this turn READ joined to `used` as
    `name @ commit` — the line under the answer already renders `used`, so a project read
    shows up there with no client change — and as structured `projects`. Unchanged when it
    read none."""
    read = code.account()
    if not read:
        return opening
    out = dict(opening or {})
    names = [f'{r["name"]} @ {r["commit"]}' if r['commit'] else r['name'] for r in read]
    out['used'] = [*out.get('used', []), *names]
    out['projects'] = read
    return out


def code_tools(base, labels_, required=False):
    """The code tools with a `project` argument naming the ticked projects — `base` as it
    is when none is ticked, so a turn without other projects is offered exactly what it was.
    `required` for a turn with no project of its own (the workspace chat)."""
    if not labels_:
        return base
    names = ', '.join(labels_)
    text = (ARG_DESCRIPTION_REQUIRED if required else ARG_DESCRIPTION).format(names=names)
    out = []
    for tool in base:
        if tool.get('name') not in ('read_file', 'grep_code'):
            out.append(tool)
            continue
        schema = dict(tool['input_schema'])
        schema['properties'] = {
            **schema['properties'],
            'project': {'type': 'string', 'enum': list(labels_), 'description': text},
        }
        if required:
            schema['required'] = [*schema.get('required', []), 'project']
        out.append({**tool, 'input_schema': schema})
    return out


def turn_code_tools(project, others, definitions, no_code_tools):
    """The code half of a turn's tools. A project's turn: its code tools, with `project` when
    another is ticked. The workspace chat has no code of its own: `no_code_tools` alone, and
    the code tools with `project` REQUIRED once a project is ticked."""
    if project is not None:
        return code_tools(definitions, others)
    if not others:
        return list(no_code_tools)
    # `definitions` already carries the non-code tools: each name once, or Claude refuses
    # the whole turn ("Tool names must be unique").
    tools = code_tools(definitions, others, required=True)
    named = {t['name'] for t in tools}
    return [*tools, *(t for t in no_code_tools if t['name'] not in named)]
