"""Why a setup step failed, in plain words, when it is one of the causes a person should never
have to dig out of a stack trace (R439 §5): out of disk, a port taken, the container runtime not
running, the wrong runtime version.

`diagnose` reads the failed command's output; where the output alone cannot say how much or by
what, it asks the machine with one of `PROBES` -- fixed, read-only commands varic chooses, never
the agent. A private registry refusing an install (`registry_auth`) is named too: on the laptop
the sandbox hides the login and varic asks for it (`setup_engine.registry_login`). Stdlib leaf,
shared: both planes read a failure the same way.
"""

from __future__ import annotations

import json
import os
import re

from setup_core import diagnose_docker, registry
from setup_core.container_argv import parse

#: The only commands `probe` is ever handed. Read-only, fixed, chosen here.
PROBES = (
    ('df', '-k'),
    ('docker', 'system', 'df'),
    ('docker', 'ps'),
    # Only ever `docker compose [-f <a file in the project>] config --format json`: it prints
    # the project's own compose file as it resolves, and starts nothing.
    ('docker', 'compose'),
    ('lsof', '-nP'),
    ('node', '--version'),
)

_DOCKERISH = frozenset({'docker', 'docker-compose', 'podman'})

_DISK = re.compile(
    r'ENOSPC|no space left on device|(?:overlay|/var/lib/docker)\S*.*input/output error'
    r'|write /var/lib/docker',
    re.I,
)
_DOCKER_DISK = re.compile(r'overlay|/var/lib/docker|input/output error', re.I)
_NEED = re.compile(
    r'\bneed(?:s|ed)?:?\s*(?:~|about\s+|at least\s+)?(\d+(?:\.\d+)?\s*[KMGT]i?B)\b', re.I
)
_PORT = re.compile(
    r'EADDRINUSE|address already in use|port is already allocated|port is already in use', re.I
)
#: The port, read only where the error itself carries one: after a host (`0.0.0.0:5432`,
#: `:::3000`, `*:80`) or `tcp :8000`. A timestamp on the same line is not a port.
_HOST_PORT = re.compile(
    r'(?:\b\d{1,3}(?:\.\d{1,3}){3}|::|\*|\blocalhost|\]|\btcp\d? ):(\d{2,5})\b', re.I
)
#: The listing Varic asks for: one JSON object a container, where a newline inside a label
#: is escaped -- no label, and nothing the CLI prints by itself, can write a row.
_PROJECT_LABEL = 'com.docker.compose.project='
_CONTAINER = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]*')
#: What `lsof` shows holding a port a container publishes.
_DOCKER_PROXY = re.compile(r'com\.docker|docker-proxy|vpnkit|rootlesskit', re.I)
_MOVE = "move THIS project's port to a free one (its compose file or `.env`)"
_DAEMON = re.compile(
    r'Cannot connect to the Docker daemon|Is the docker daemon running|error during connect'
    r'|docker\.sock: connect: (?:no such file|connection refused)|Cannot connect to Podman',
    re.I,
)
_ENGINE = re.compile(
    r'Unsupported engine|engine "node" is incompatible|ERR_PNPM_UNSUPPORTED_ENGINE|EBADENGINE',
    re.I,
)
_WANT = (
    re.compile(r'(?:wanted|Required):\s*\{"node":"([^"]+)"'),
    re.compile(r'Expected version:?\s*"([^"]+)"'),
    re.compile(r'Expected version:\s*(\S[^\n]*)'),
    re.compile(r"required: \{ node: '([^']+)'"),
)
_FOUND = (
    re.compile(r'(?:current|Actual):\s*\{[^}]*"node":"v?([\d.]+)"'),
    re.compile(r'Got:?\s*"?v?([\d.]+)'),
    re.compile(r"current: \{ node: 'v?([\d.]+)'"),
)
_UNITS = {'B': 1, 'KB': 1e3, 'MB': 1e6, 'GB': 1e9, 'TB': 1e12}


def _gb(n_bytes: float) -> str:
    return f'{n_bytes / 1e9:.1f} GB'


def _size(text: str) -> float:
    m = re.match(r'([\d.]+)\s*([KMGT]?B)', text.strip(), re.I)
    return float(m.group(1)) * _UNITS[m.group(2).upper()] if m else 0.0


def _program(argv: list) -> str:
    return os.path.basename(str(argv[0])) if argv else ''


def _docker_df(probe) -> tuple[float, float]:
    """`(used, reclaimable)` bytes across images, containers, volumes and build cache."""
    used = reclaimable = 0.0
    for line in (probe(['docker', 'system', 'df']) or '').splitlines()[1:]:
        sizes = re.findall(r'\d+(?:\.\d+)?\s*[KMGT]?B\b', line)
        if len(sizes) >= 2:
            used += _size(sizes[-2])
            reclaimable += _size(sizes[-1])
    return used, reclaimable


#: The path an out-of-space error names (`[Errno 28] No space left on device: '/x/y'`).
_FULL_PATH = re.compile(r"No space left on device: '(/[^']+)'")


def _free(probe, where: str = '.') -> tuple[str, str]:
    """`(free, mount)` for the filesystem at `where`, from `df -k`, or ('', '')."""
    lines = [ln.split() for ln in (probe(['df', '-k', where]) or '').splitlines()[1:] if ln.strip()]
    if not lines or len(lines[-1]) < 6:
        return '', ''
    row = lines[-1]
    try:
        # `df -k`: KiB, the fourth column is what is available; macOS adds inode columns.
        free = float(row[3]) * 1024
    except ValueError:
        return '', ''
    return f'{free / 1024**3:.1f} GB', row[-1]


def _disk(argv, output, probe) -> dict:
    step = ' '.join(argv)
    action = 'free disk space, then run it again'
    if _program(argv) in _DOCKERISH and _DOCKER_DISK.search(output):
        used, reclaimable = _docker_df(probe)
        action = (
            '`docker system prune` frees what Docker is not using -- it deletes images and '
            "build cache, so it is theirs to run -- or raise Docker Desktop's disk limit"
        )
        if used:
            return {
                'cls': 'disk_full',
                'message': (
                    f"Out of disk space: Docker's disk is full -- {_gb(used)} used, "
                    f'{_gb(reclaimable)} of it reclaimable.'
                ),
                'action': action,
            }
        return {
            'cls': 'disk_full',
            'message': f"Out of disk space: Docker's disk is full, so `{step}` could not write.",
            'action': action,
        }
    # The disk that filled, when the error names it: a cage's HOME is its own 1 GB tmpfs, and
    # `df .` there said "40 GB free on /work/app" about a pip install that filled HOME.
    named = _FULL_PATH.search(output)
    free, mount = _free(probe, os.path.dirname(named.group(1))) if named else ('', '')
    if not free:
        free, mount = _free(probe)
    need = _NEED.search(output)
    if free and need:
        message = f'Out of disk space: {free} free on {mount}, needs ~{need.group(1)}.'
    elif free:
        message = f'Out of disk space: {free} free on {mount}, and `{step}` needed more.'
    else:
        message = f'Out of disk space: `{step}` could not write (no space left on device).'
    return {'cls': 'disk_full', 'message': message, 'action': action}


def _host_port(argv: list) -> list:
    """The HOST port a command line names: `-p 15432:5432` publishes 15432, and `0.0.0.0:8000`
    is 8000."""
    ports = []
    for i, a in enumerate(argv[1:], 1):
        if argv[i - 1] in ('-p', '--publish') or a.startswith('--publish='):
            parts = a.rpartition('=')[2].split('/')[0].split(':')
            host = parts[-2] if len(parts) > 1 else parts[0]
            ports += [host] if host.isdigit() else []
        else:
            ports += _HOST_PORT.findall(a)
    return ports


def _rows(listed: str) -> list:
    """`(name, compose project, published ports)` for every container in `docker ps --format
    '{{json .}}'`. A line that is not an object is not a row; a row that cannot be read voids
    the listing -- one that is not what was asked for names nobody."""
    rows = []
    for line in (listed or '').splitlines():
        if not line.startswith('{'):
            continue
        try:
            row = json.loads(line)
            name, labels, ports = row['Names'], row.get('Labels') or '', row.get('Ports') or ''
        except (ValueError, KeyError, TypeError):
            return []
        if not all(isinstance(v, str) for v in (name, labels, ports)):
            return []
        if not _CONTAINER.fullmatch(name):
            return []
        projects = [
            part[len(_PROJECT_LABEL) :]
            for part in labels.split(',')
            if part.startswith(_PROJECT_LABEL)
        ]
        published = [int(p) for p in _PUBLISHED.findall(ports)]
        rows.append((name, projects[0] if len(projects) == 1 else '', published))
    return rows


def _holder(listed: str) -> tuple[str, str]:
    """`(name, compose project)` of the first container listed, or ('', '')."""
    return next(((name, label) for name, label, _ports in _rows(listed)), ('', ''))


#: How many ports one diagnosis names, and how far past a taken port a free one is looked for.
_MAX_PORTS = 12
_NEARBY = range(10, 200)
_PUBLISHED = re.compile(r':(\d{2,5})->')
_LISTENS = re.compile(r':(\d{2,5})$')


def _taken(probe, project: str) -> tuple[set, dict, bool]:
    """`(every host port in use, {port: what holds it} for those not this project's own,
    whether the machine could be read)` -- from the containers' published ports and the
    listening sockets, as they are right now."""
    busy, clash = set(), {}
    for name, label, published in _rows(probe(['docker', 'ps', '--format', '{{json .}}'])):
        busy.update(published)
        if not (project and label == project):
            clash.update(dict.fromkeys(published, f'container {name}'))
    lines = (probe(['lsof', '-nP', '+c', '0', '-iTCP', '-sTCP:LISTEN']) or '').splitlines()
    for ln in lines[1:]:
        cols = ln.split()
        at = _LISTENS.search(cols[-2]) if len(cols) > 2 and cols[-1] == '(LISTEN)' else None
        if at:
            port = int(at.group(1))
            if port not in busy:
                clash[port] = 'a container' if _DOCKER_PROXY.search(cols[0]) else cols[0]
            busy.add(port)
    return busy, clash, bool(lines) and lines[0].startswith('COMMAND')


def _wanted(argv: list, probe) -> list:
    """Every host port this project's compose file publishes, when the failed command is a
    plain `docker compose ... up` over files inside the project: read with `compose config`,
    which starts nothing. [] when it is anything else -- an `env` prefix, another project
    (`-p`), a file outside -- or cannot be read."""
    tokens = [str(a) for a in argv]
    read = parse(tokens) if tokens[:1] == ['docker'] else None
    if not read or not read['compose'] or read['verb'] not in ('up', 'start', 'restart', 'create'):
        return []
    files = []
    for flag, value in read['globals']:
        inside = value and not os.path.isabs(value) and not os.path.normpath(value).startswith('..')
        if flag not in ('-f', '--file', '--profile') or not inside:
            return []
        files += [flag, value]
    out = probe(['docker', 'compose', *files, 'config', '--format', 'json']) or ''
    start = 0 if out.startswith('{') else out.find('\n{') + 1
    try:
        services = json.loads(out[start:])['services']
        ports = [p for svc in services.values() for p in svc.get('ports') or []]
        return sorted({int(p['published']) for p in ports if str(p.get('published', '')).isdigit()})
    except (ValueError, KeyError, TypeError, AttributeError):
        return []


def _move(found: dict, argv, probe, project: str) -> dict:
    """The whole of it in one diagnosis: every other port this project is about to publish
    that is taken too, and for each a nearby port that is free right now -- so its ports move
    in one edit, not one failed start at a time."""
    if not found.pop('move', False):
        return found
    port = int(found['key'].rpartition(':')[2])
    busy, clash, readable = _taken(probe, project)
    if not readable:
        return found
    wanted = [p for p in _wanted(argv, probe) if p != port]
    also = [p for p in wanted if p in clash][: _MAX_PORTS - 1]
    free: dict = {}
    for p in (port, *also):
        spare = (p + n for n in _NEARBY if p + n < 65536)
        ok = (c for c in spare if c not in busy and c not in wanted and c not in free.values())
        free[p] = next(ok, None)
    free = {p: c for p, c in free.items() if c and c != port}
    if not free:
        return found
    message = found['message']
    if also:
        message += ' Also taken: ' + ', '.join(f'{p} ({clash[p]})' for p in also) + '.'
    message += ' Free right now: ' + ', '.join(f'{p}→{c}' for p, c in free.items()) + '.'
    return {
        **found,
        'message': message,
        'action': (
            "move this project's ports to exactly those, all in one edit (its compose file "
            'or `.env`), then start again; never stop what holds them. In a compose override '
            'file a `ports:` list is ADDED to the base one: write `ports: !override` before '
            'the new list, or the old ports are still published'
        ),
    }


def _port(argv, output, probe, project: str = '', own=()) -> dict:
    line = next((ln for ln in output.splitlines() if _PORT.search(ln)), '')
    ports = _HOST_PORT.findall(line) or _host_port(argv)
    if not ports:
        return {
            'cls': 'port_in_use',
            'message': 'A port it needs is taken by something else.',
            'action': 'find what holds the port, or use another one',
        }
    port = ports[-1]
    found = {'cls': 'port_in_use', 'key': f'port_in_use:{port}'}
    # A container first: `lsof` on a Mac only sees Docker's own proxy holding it.
    listed = probe(['docker', 'ps', '--filter', f'publish={port}', '--format', '{{json .}}'])
    container, label = _holder(listed or '')
    # This project's own only when its compose label says so: a name that starts the same
    # way (`shop-7-api-9-db-1` beside project `shop-7`) is someone else's.
    if container and project and label == project:
        return {
            **found,
            'message': (
                f'Port {port} is taken by container {container} -- this project’s own container '
                'from an earlier run.'
            ),
            'action': 'reuse it (`docker compose up` picks it up again), or stop it first',
        }
    if container:
        return {
            **found,
            'message': (
                f'Port {port} is taken by container {container}, which is not this project’s.'
            ),
            'action': f'{_MOVE}; never stop or remove a container that is not this project’s',
            'move': True,
        }
    lsof = ['lsof', '-nP', '+c', '0', f'-iTCP:{port}', '-sTCP:LISTEN']
    for ln in (probe(lsof) or '').splitlines()[1:]:
        cols = ln.split()
        if len(cols) < 2 or not cols[1].isdigit():
            continue
        if _DOCKER_PROXY.search(cols[0]):
            break
        if int(cols[1]) in set(own):
            return {
                **found,
                'message': (
                    f'Port {port} is taken by {cols[0]} (pid {cols[1]}) -- a service this run '
                    'started.'
                ),
                'action': 'use the one already running, or stop it (`stop_service`) first',
            }
        return {
            **found,
            'message': (
                f'Port {port} is taken by {cols[0]} (pid {cols[1]}) on this machine, not a '
                'container; varic cannot tell whose it is.'
            ),
            'action': f'{_MOVE}, or ask them before stopping it',
            'move': True,
        }
    return {
        **found,
        'message': f'Port {port} is taken by something varic could not name.',
        'action': f'{_MOVE}, or ask them what holds {port}',
        'move': True,
    }


def _runtime(output, probe) -> dict:
    want = next((m.group(1).strip() for r in _WANT for m in [r.search(output)] if m), '')
    found = next((m.group(1) for r in _FOUND for m in [r.search(output)] if m), '')
    if not found:
        found = (probe(['node', '--version']) or '').strip().lstrip('v')
    return {
        'cls': 'wrong_runtime',
        'message': (
            f'Node {found or "(unknown version)"} found; project needs {want or "another version"} '
            '(package.json engines).'
        ),
        'action': f'install a Node that satisfies {want} (nvm install)' if want else 'nvm install',
    }


#: Where a denial is of a READ: the private and credential folders the sandbox hides.
_PRIVATE = re.compile(
    r'/(?:\.ssh|\.aws|\.azure|\.gnupg|\.kube|\.config|\.npmrc|\.yarnrc|\.pypirc|\.netrc'
    r'|\.git-credentials|\.claude|\.varic|Documents|Desktop|Downloads|Library/Keychains)(?:/|$)'
)


def _sandbox(output: str) -> dict:
    """The laptop's sandbox refused a write (or a credential folder): say where, so the agent
    works inside the project instead of trying again."""
    line = next(
        (ln for ln in output.splitlines() if re.search(r'Operation not permitted|EPERM', ln)), ''
    )
    path = re.search(r"(/[^\s:'\",)]+)", line)
    where = path.group(1) if path else 'a place'
    if _PRIVATE.search(where) or re.match(r'(?:cat|head|tail|less|more|grep|cp|open):', line):
        return {
            'cls': 'sandbox',
            'message': f"Setup's sandbox blocked reading {where} (a private folder).",
            'action': (
                'setup may not read personal or credential files; work from the project, and if '
                'it truly needs that file, ask them for it'
            ),
        }
    return {
        'cls': 'sandbox',
        'message': f"Setup's sandbox blocked writing {where} outside the project.",
        'action': (
            'keep what it writes inside the project folder, its temp dir or a package cache; '
            'do not retry it another way -- if it truly must write there, say so and stop'
        ),
    }


def _registry(argv, output: str, sandboxed: bool) -> dict | None:
    denied = registry.denied_file(output) if sandboxed else ''
    found = {'tool': denied, 'strong': True, 'evidence': ''} if denied else None
    found = found or registry.failure(argv, output)
    if not found:
        return None
    tool = found['tool']
    return {
        'cls': 'registry_auth',
        'tool': tool,
        'strong': found['strong'],
        'message': (
            f'The install needs a private {tool} registry login'
            + (f' ({found["evidence"]}).' if found['evidence'] else ' (the sandbox hid it).')
        ),
        'action': (
            "setup's sandbox hides their login; do not retry the install or work around it "
            'until they answer whether setup may use it'
            if sandboxed
            else f'stop retrying installs of the private package and put "{registry.BLOCKED}" '
            'in blocked_by'
        ),
    }


def diagnose(
    argv,
    exit_code,
    output: str,
    probe,
    project: str = '',
    sandboxed: bool = False,
    own=(),
) -> dict | None:
    """`{cls, message, action}` for a failed command whose cause is one of the named four, or
    None. `probe(argv) -> output` runs one of `PROBES` on the machine the command ran on.
    `own`: the pids of the services this run started and still has up."""
    if exit_code == 0:
        return None
    argv = [str(a) for a in argv or []]
    output = output or ''
    if _program(argv) in _DOCKERISH and diagnose_docker.found(output):
        return diagnose_docker.found(output, probe)
    login = _registry(argv, output, sandboxed)
    if login:
        return login
    if sandboxed and re.search(r'Operation not permitted|\bEPERM\b', output):
        return _sandbox(output)
    if _DISK.search(output):
        return _disk(argv, output, probe)
    if _DAEMON.search(output):
        return {
            'cls': 'daemon_down',
            'message': "Docker isn't running.",
            'action': 'open -a Docker',
        }
    if _PORT.search(output):
        return _move(_port(argv, output, probe, project, own), argv, probe, project)
    if _ENGINE.search(output):
        return _runtime(output, probe)
    return None
