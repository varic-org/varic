"""The question a permission card asks: one short sentence a person can say yes or no to.

The classifier's reason says WHY a command asks ("`git commit` changes your repository ...");
the card needs WHAT it would do, in the person's words ("Let setup run `git commit -m wip`?").
The same tables the classifier reads decide which kind of question it is, in the classifier's
order, so the question never names a different danger from the reason under it.

Stdlib leaf, like the rest of `setup_core`: both planes ask the same question.
"""

from __future__ import annotations

import json
import os
import re
import shutil

from setup_core import classify_rules, netguard, runtimes
from setup_core.classify import dependency_change, is_destructive, nested, steered, unwrap
from setup_core.classify_rules import (
    ALWAYS_GLOBAL,
    CONTAINER_RUNTIMES,
    GIT_WRITE,
    GLOBAL_FLAGS,
    MACHINE_INSTALL,
    STATEFUL_CLIENTS,
    inline_code,
    machines_own,
    stops_process,
)
from setup_core.container_argv import mounts, parse
from setup_core.grants import always_asks, grant_key, recommends, what  # noqa: F401 -- re-export

_SHORT = 40


def _short(argv: list) -> str:
    text = ' '.join(str(a) for a in argv)
    return text if len(text) <= _SHORT else text[: _SHORT - 1].rstrip() + '…'


def permission_question(argv, *, where: str = 'this Mac') -> str:
    """The card's question for a command the classifier asked about. `where` names the machine."""
    tokens = [str(a) for a in argv or []] if not isinstance(argv, str) else []
    if not tokens:
        return 'Let setup run this command?'
    if tokens[0] == runtimes.CONSENT_PROGRAM:
        return runtimes.consent_question(tokens, where=where)
    inners = unwrap(tokens)[1]
    if steered(tokens):
        # What aims it elsewhere is the whole danger: said in full, never cut.
        return (
            f'Let setup run `{_short(nested(tokens)[-1])}` with `{" ".join(steered(tokens))}` '
            f'on {where}? That aims it at another project or another Docker, not this '
            'project’s own containers.'
        )
    if inners:
        return permission_question(inners[0], where=where)
    program = os.path.basename(tokens[0])
    args = tokens[1:]
    sub = next((a for a in args if not a.startswith('-')), None)
    manifest = dependency_change(tokens)
    if manifest:
        return f"Change the project's dependencies ({' '.join(tokens)})? This edits {manifest}."
    for t in args:
        host, kind = netguard.reaches_internal(t.partition('=')[2] if t.startswith('-') else t)
        if kind:
            return f'Let setup reach {host} ({kind} address) from {where}?'
    if is_destructive(tokens):
        return f'Let setup run `{_short(tokens)}`? It deletes data.'
    if program in STATEFUL_CLIENTS:
        return f'Let setup connect to a database with `{_short(tokens)}`?'
    if inline_code(program, args):
        return f'Let setup run a {program} program it wrote inline?'
    if stops_process(program, args):
        return f'Stop a process on {where} with `{_short(tokens)}`?'
    if program == 'git' and sub in GIT_WRITE:
        return f'Let setup run `{_short(tokens)}` in your repository?'
    if (program, None) in MACHINE_INSTALL or (program, sub) in MACHINE_INSTALL:
        return f'Install {what(program, args)} on {where}?'
    if (
        (program, sub) in ALWAYS_GLOBAL
        or (program, None) in ALWAYS_GLOBAL
        or any(t in GLOBAL_FLAGS for t in args)
    ):
        return f'Install {what(program, args)} for every project on {where}?'
    if program in CONTAINER_RUNTIMES and not machines_own(tokens[0]):
        return (
            f'Let setup run `{_short(tokens)}`? `{tokens[0]}` is a file with the name of '
            f'{program}, not the {program} on {where}.'
        )
    if program in CONTAINER_RUNTIMES:
        return _container_question(tokens, program, sub, where)
    return f'Let setup run `{_short(tokens)}`?'


def _container_question(tokens: list, program: str, sub, where: str) -> str:
    """Names the verb it asks about: a card that says "Start containers" over `docker stop` is
    a yes to something else (R439)."""
    read = parse(tokens)
    tool = (
        f'{program} compose'
        if read and read['compose'] and program != 'docker-compose'
        else program
    )
    verb = read['verb'] if read else sub
    host = [m for m in (mounts(read['opts']) or []) if m.startswith(('/', '~'))] if read else []
    if host:
        # The mount leads: it is the danger, whatever the container then runs.
        whose = 'your Mac’s' if where == 'this Mac' else 'the box’s'
        return (
            f'Give a container {whose} `{host[0]}` — it can read and change everything there. '
            f'Start it with {tool} on {where}?'
        )
    if read and read['renews']:
        return (
            f'Recreate containers and throw away their anonymous volumes with {tool} on {where}? '
            'It deletes data.'
        )
    if read and read['inner']:
        return f'Run `{_short(read["inner"])}` inside a container on {where}?'
    if verb in ('up', 'start', 'restart', 'run', 'create'):
        inside = [m for m in (mounts(read['opts']) or []) if m.startswith('.')] if read else []
        if inside:
            name = os.path.normpath(inside[0])
            what = 'the project folder' if name == '.' else f'the project’s `{name}` folder'
            return f'Start containers with {tool} on {where}, with {what} mounted?'
        return f'Start containers with {tool} on {where}?'
    if verb in ('stop', 'kill', 'pause'):
        return f'Stop containers with `{_short(tokens)}` on {where}?'
    if verb in ('rm', 'down', 'rmi'):
        return f'Remove containers with `{_short(tokens)}` on {where}? It deletes data.'
    if verb in ('build', 'pull'):
        return f'{verb.capitalize()} images with {tool} on {where}?'
    return f'Let setup run `{_short(tokens)}` on {where}?'


#: Verbs that halt or take away containers named on the command line, as the card says them.
_ENDS = {
    'stop': 'Stop',
    'kill': 'Stop',
    'pause': 'Pause',
    'unpause': 'Unpause',
    'rm': 'Remove',
    'remove': 'Remove',
    'disconnect': 'Disconnect',
}
_ENDS_VALUED = frozenset({'-t', '--time', '--timeout', '-s', '--signal'})
#: The listing Varic asks for: one JSON object a container. A newline inside a label is
#: escaped there, so no label can write a row of its own.
LISTING = ('ps', '-a', '--no-trunc', '--format', '{{json .}}')
_PROJECT_LABEL = 'com.docker.compose.project='
_ID = re.compile(r'[0-9a-f]{12,64}')
_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]*')


def listing_argv(argv) -> list:
    """The read-only command that lists containers for a card about `argv`, or [] when there
    is none Varic may run. The tool is named bare (`docker`, `podman` -- never `./docker`, a
    file of the agent's) and what runs is the machine's own (`machines_own`), by its real path:
    found in `classify_rules.TRUSTED_DIRS`, or on the app's PATH as a link into one."""
    name = str(argv[0]) if argv else ''
    if name not in ('docker', 'podman'):
        return []
    for path in (os.pathsep.join(classify_rules.TRUSTED_DIRS), None):
        found = shutil.which(name, path=path)
        if found and os.path.isabs(found) and machines_own(found):
            return [os.path.realpath(found), *LISTING]
    return []


def _ending(argv) -> tuple[str, list]:
    """`(the card's verb, the containers named)` for a docker command that stops, pauses,
    removes or disconnects containers by name; ('', []) for anything else."""
    tokens = [str(a) for a in argv or []]
    read = parse(tokens)
    if not read or read['compose']:
        return '', []
    verb, rest = read['verb'], tokens[tokens.index(read['verb']) + 1 :]
    group = verb if verb in ('container', 'network') else ''
    if group:
        verb, rest = (rest[0], rest[1:]) if rest else ('', [])
    if verb not in _ENDS or (verb == 'disconnect') != (group == 'network'):
        return '', []
    named = [
        t
        for i, t in enumerate(rest)
        if not t.startswith('-') and (i == 0 or rest[i - 1] not in _ENDS_VALUED)
    ]
    # `network disconnect NET CONTAINER`: the network is not what is cut off.
    return _ENDS[verb], named[1:] if group == 'network' else named


def ended(argv) -> list:
    """The containers a `docker stop / kill / pause / rm / network disconnect` names, as typed."""
    return _ending(argv)[1]


def containers(listing: str) -> list:
    """`(id, name, compose project)` for every container in `LISTING`'s output. A line that is
    not an object (a warning the CLI printed) is not a row; a row that cannot be read voids
    the whole listing -- nothing is identified from a listing that is not what Varic asked for."""
    rows = []
    for line in (listing or '').splitlines():
        if not line.startswith('{'):
            continue
        try:
            row = json.loads(line)
            ident, name, labels = row['ID'], row['Names'], row.get('Labels') or ''
        except (ValueError, KeyError, TypeError):
            return []
        if not (isinstance(ident, str) and isinstance(name, str) and isinstance(labels, str)):
            return []
        if not (_ID.fullmatch(ident) and _NAME.fullmatch(name)):
            return []
        # One project label, or it is nobody's: two is a label written to look like one.
        projects = [
            part[len(_PROJECT_LABEL) :]
            for part in labels.split(',')
            if part.startswith(_PROJECT_LABEL)
        ]
        rows.append((ident, name, projects[0] if len(projects) == 1 else ''))
    return rows


def _resolve(target: str, rows: list):
    """The row docker itself would act on: the exact name, else the whole id, else the ONE id
    it is a prefix of. None when it is none of those, or more than one."""
    if not target:
        return None
    for exact in (1, 0):
        hit = next((r for r in rows if r[exact] == target), None)
        if hit:
            return hit
    hits = [r for r in rows if r[0].startswith(target)]
    return hits[0] if len(hits) == 1 else None


def whose_question(argv, listing: str, project: str, *, where: str = 'this Mac') -> str:
    """The card for a command that stops or removes containers by name or id: WHOSE they are.
    Ids alone say nothing, and a yes to "stop 05a05db0d39d" took down another project (2026-10-04).
    `listing` is `LISTING`'s output; `project` this project's compose name. A container is this
    project's own only when its compose label says so -- a name that merely starts like it is
    not. '' when the command names none."""
    verb, targets = _ending(argv)
    if not targets:
        return ''
    rows = containers(listing)
    found = [(t, _resolve(t, rows)) for t in targets]
    unknown = [t for t, row in found if row is None]
    names = [row[1] for _t, row in found if row]
    others = [row[1] for _t, row in found if row and not (project and row[2] == project)]
    tail = ' It deletes data.' if verb == 'Remove' else ''
    one = len(unknown) == 1
    if unknown:
        return (
            f'{verb} {_listed(unknown)} on {where}? Varic could not identify '
            f'{"it" if one else "them"}, so it cannot say whose {"it is" if one else "they are"}.'
            f'{tail}'
        )
    if others:
        one = len(others) == 1
        return (
            f'{verb} {_listed(names)} on {where}? {_listed(others)} '
            f'{"is" if one else "are"} not this project’s: '
            f'{"it belongs" if one else "they belong"} to something else '
            f'running on {where}.{tail}'
        )
    return f'{verb} this project’s own {_listed(names)} on {where}?{tail}'


def _listed(names: list) -> str:
    return ', '.join(f'`{n}`' for n in names)
