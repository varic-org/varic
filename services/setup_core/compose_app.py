"""Whether the repository runs its OWN code inside a compose service, and which one.

A compose service that builds from a folder of this repository and mounts that same folder
into the container is how the project runs that code: the README says `docker compose up`,
and its settings can name paths that exist only in the container (`STATIC_ROOT =
"/app/staticfiles/"`). Setup that ran the same code directly on the machine met exactly that
and stopped, on a repository that works for everyone who follows its README. So Varic reads
it from the files and says it first, the same way on both planes; the agent does not have to
notice it.

Stdlib leaf, read loosely like `dbdetect._compose`: no YAML parser in the stdlib.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

FILES = ('compose.yaml', 'compose.yml', 'docker-compose.yml', 'docker-compose.yaml')
_HERE = frozenset({'.', './', '${PWD}', '$PWD'})


@dataclass
class Service:
    name: str
    build: str = ''
    mounts: list = field(default_factory=list)  # (source, target)
    ports: list = field(default_factory=list)  # host ports
    command: str = ''
    dockerfile: str = ''  # as written, relative to the build context
    stage: str = ''  # build.target
    args: dict = field(default_factory=dict)  # build.args, as written
    volumes: list = field(default_factory=list)  # anonymous: `- /app/node_modules`


@dataclass
class App:
    """A service that runs this repository's code: built from `folder`, mounted at `target`."""

    file: str
    service: str
    folder: str
    target: str
    ports: list
    command: str
    outside: list  # mount sources outside the project: `../shared`, the Docker socket
    dockerfile: str = ''
    stage: str = ''
    args: dict = field(default_factory=dict)
    volumes: list = field(default_factory=list)


def _clean(value: str) -> str:
    return value.strip().strip('"\'').strip()


def _norm(path: str) -> str:
    p = _clean(path)
    if p in _HERE:
        return '.'
    return os.path.normpath(p) if p.startswith('./') or not p.startswith(('/', '~', '$')) else p


def services(text: str) -> list:
    """Every service with what it builds from, mounts, publishes and runs."""
    out: list = []
    cur = None
    in_services = False
    block = sub = ''
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        if re.match(r'^services:\s*$', line):
            in_services = True
            continue
        if re.match(r'^\S', line):
            in_services, cur = False, None
            continue
        if not in_services:
            continue
        head = re.match(r'^  ([A-Za-z0-9_.-]+):\s*$', line)
        if head:
            cur = Service(head.group(1))
            out.append(cur)
            block = ''
            continue
        if cur is None:
            continue
        key = re.match(r'^    ([A-Za-z_]+):\s*(.*)$', line)
        if key:
            block, value, sub = key.group(1), _clean(key.group(2)), ''
            if block == 'build' and value:
                cur.build = _norm(value)
            elif block == 'command' and value:
                cur.command = value
            continue
        if block == 'build':
            sub = _build_line(cur, line, sub)
            continue
        item = re.match(r'^\s+-\s*(.+)$', line)
        if item and block == 'volumes':
            parts = _clean(item.group(1)).split(':')
            if len(parts) >= 2 and parts[0]:
                cur.mounts.append((parts[0], parts[1]))
            elif parts[0].startswith('/'):
                cur.volumes.append(os.path.normpath(parts[0]))
        elif item and block == 'ports':
            nums = re.findall(r'(\d+)', _clean(item.group(1)).rsplit(':', 1)[0])
            if nums and ':' in item.group(1):
                cur.ports.append(int(nums[-1]))
    return out


def _build_line(svc: Service, line: str, sub: str) -> str:
    """One line under `build:`; returns the sub-block it is in (`args`, or '')."""
    key = re.match(r'^      ([A-Za-z_]+):\s*(.*)$', line)
    if key:
        name, value = key.group(1), _clean(key.group(2))
        if name == 'context' and value:
            svc.build = _norm(value)
        elif name == 'dockerfile':
            svc.dockerfile = value
        elif name == 'target':
            svc.stage = value
        return name
    if sub == 'args':
        pair = re.match(r'^\s+(?:-\s*)?([A-Za-z_][A-Za-z0-9_]*)\s*(?:[:=]\s*(.*))?$', line)
        if pair:
            svc.args[pair.group(1)] = _clean(pair.group(2) or '')
    return sub


def _outside(source: str) -> bool:
    s = _clean(source)
    if not s.startswith(('/', '.', '~', '$')):
        return False  # a named volume
    return 'docker.sock' in s or s.startswith(('/', '~', '..')) or s.startswith('$HOME')


def detect(root: str) -> list:
    """Every service in the root compose file that runs this repository's own code."""
    for name in FILES:
        try:
            with open(os.path.join(root, name), encoding='utf-8', errors='replace') as fh:
                text = fh.read()
        except OSError:
            continue
        apps = []
        for svc in services(text):
            if not svc.build:
                continue
            target = next((t for s, t in svc.mounts if _norm(s) == svc.build), '')
            if not target:
                continue
            outside = [s for s, _ in svc.mounts if _outside(s)]
            apps.append(App(name, svc.name, svc.build, target, svc.ports, svc.command, outside,
                            svc.dockerfile, svc.stage, svc.args, svc.volumes))  # fmt: skip
        return apps
    return []


#: Where the cage never mounts a project folder: Varic's own paths and the system's.
_RESERVED = (
    '/work', '/tmp', '/opt/varic', '/proc', '/sys', '/dev', '/etc', '/bin', '/sbin', '/lib',
    '/lib64', '/usr/bin', '/usr/sbin', '/usr/lib', '/usr/local', '/usr/share', '/root',
    '/run', '/boot', '/home/node', '/var/lib', '/var/run',
)  # fmt: skip


def reserved(target: str) -> bool:
    """A container path Varic or the system owns, or a parent of one (`/usr`, `/opt`), which
    project code is never put at: mounted there, it hides what the container runs on."""
    t = os.path.normpath(target)
    return t == '/' or any(
        t == r or t.startswith(r + '/') or r.startswith(t + '/') for r in _RESERVED
    )


def mountable(apps: list) -> list:
    """`(folder, target)` the cage mounts the project at TOO, where its compose file does, so
    a path its settings name inside that container (`/app/staticfiles`) exists and is
    writable here, with no change to the project (2026-12-13). Parents first; a target
    Varic or the system owns, or a second claim on one, is left out."""
    out, seen = [], set()
    for a in apps:
        target = os.path.normpath(a.target) if a.target.startswith('/') else ''
        folder = os.path.normpath(a.folder)
        if not target or reserved(target) or target in seen or folder.startswith('..'):
            continue
        seen.add(target)
        out.append((folder, target))
    return sorted(out, key=lambda m: m[1].count('/'))


def facts_block(apps: list, *, contained: bool) -> str:
    """What the first prompt says about it, or '' when the repository runs nothing in compose."""
    if not apps:
        return ''
    lines = ['How this repository runs its own code:']
    for a in apps:
        where = 'this repository' if a.folder == '.' else f'`{a.folder}`'
        ports = f' (ports {", ".join(map(str, a.ports))})' if a.ports else ''
        cmd = f' and runs `{a.command}`' if a.command else ''
        lines.append(
            f'- `{a.file}` service `{a.service}` builds from {where}, mounts it at '
            f'`{a.target}`{cmd}{ports}.'
        )
    first = apps[0]
    names = ' '.join(a.service for a in apps)
    if contained:
        mounted = ', '.join(f'`{t}`' for _, t in mountable(apps))
        same = (
            f'Varic mounts it here at the same place too ({mounted}), so paths its settings '
            'name inside that container exist and are writable here, and are the same files. '
            if mounted
            else ''
        )
        lines.append(
            'There is no Docker in this container, so you run that code here directly. '
            f'{same}A path it names that is NOT under {mounted or f"`{first.target}`"} may not '
            'exist: where the project reads it from the environment, set it; where a tracked '
            'file fixes it, ask the person, and only after a no is it a `blocked_by` naming the '
            'file and the setting -- never a workaround.'
        )
        return '\n'.join(lines)
    lines.append(
        'That is how this project runs that code, and how you run it too: start it with compose '
        f'(`docker compose up -d {names}`), published ports moved in your override file when '
        'they are taken, and run its one-off commands (migrations, creating a user) inside the '
        f'container (`docker compose run --rm {first.service} ...` or `exec`). '
        'Never run the same code directly on this machine instead: its settings can name paths '
        f'that exist only in the container (`{first.target}/...`). The runtimes listed above '
        'are for what the project runs outside compose, such as a frontend dev server.'
    )
    outside = sorted({s for a in apps for s in a.outside})
    if outside:
        lines.append(
            'It also mounts from outside this project: '
            + ', '.join(f'`{s}`' for s in outside)
            + '. Say so when Varic asks to start containers. If that is refused, finish with '
            '`blocked_by` naming it -- never fall back to running the code on this machine.'
        )
    return '\n'.join(lines)
