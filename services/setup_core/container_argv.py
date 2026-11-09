"""A container command, read the way docker reads it: its verb, its options in every spelling
(`-v/:/h`, `-v=/:/h`, `--volume=`, `--volume x`, `--mount=`, `-itv x`), its mounts, and the
command it runs INSIDE the container. What cannot be read is `None`, and the caller treats that
as a command that always asks: a flag varic does not know is where a mount hides (R439 §2).

Stdlib leaf, shared by both planes. Pure syntax: what is safe is `grants`' call.
"""

from __future__ import annotations

import hashlib
import os
import re

#: Short flags that stand alone, and short flags that take a value (`-v x`, `-vx`, `-v=x`).
_SHORT_BOOL = frozenset('ditTPq')
_SHORT_VALUED = frozenset('vpeuwhmlc')

_RUN_LONG_VALUED = frozenset(
    '--volume --mount --publish --env --env-file --name --workdir --user --entrypoint --platform '
    '--label --restart --hostname --add-host --memory --memory-swap --cpus --cpu-shares '
    '--cpuset-cpus --network --net --network-alias --pid --ipc --uts --userns --cgroupns '
    '--cap-add --cap-drop --device --security-opt --volumes-from --health-cmd --health-interval '
    '--health-timeout --health-retries --log-driver --log-opt --shm-size --tmpfs --dns --ulimit '
    '--gpus --ip --mac-address --expose --link --cidfile --pull --stop-signal --stop-timeout '
    '--group-add --detach-keys --index'.split()
)
_RUN_LONG_BOOL = frozenset(
    '--rm --detach --interactive --tty --init --read-only --privileged --no-deps '
    '--service-ports --use-aliases --build --no-TTY --quiet-pull --remove-orphans '
    '--publish-all --no-healthcheck --sig-proxy'.split()
)
#: Compose's own flags before its verb.
_COMPOSE_VALUED = frozenset(
    '-f --file -p --project-name --profile --env-file --project-directory --ansi --progress '
    '--parallel'.split()
)
_COMPOSE_BOOL = frozenset('--dry-run --compatibility --verbose'.split())


def _flags(
    args: list,
    long_valued=_RUN_LONG_VALUED,
    long_bool=_RUN_LONG_BOOL,
    short_valued=_SHORT_VALUED,
):
    """`(options, rest)`: `options` as `(name, value)` pairs up to the first operand, or None
    when a flag is one varic does not know."""
    opts, i = [], 0
    while i < len(args):
        t = args[i]
        if t == '--':
            return opts, args[i + 1 :]
        if not t.startswith('-') or t == '-':
            return opts, args[i:]
        if t.startswith('--'):
            name, eq, value = t.partition('=')
            if eq:
                opts.append((name, value))
            elif name in long_valued:
                if i + 1 >= len(args):
                    return None
                opts.append((name, args[i + 1]))
                i += 1
            elif name in long_bool:
                opts.append((name, ''))
            else:
                return None
            i += 1
            continue
        chars = t[1:]
        for j, ch in enumerate(chars):
            if ch in _SHORT_BOOL:
                opts.append((f'-{ch}', ''))
                continue
            if ch not in short_valued:
                return None
            glued = chars[j + 1 :].removeprefix('=')
            if glued:
                opts.append((f'-{ch}', glued))
            elif i + 1 < len(args):
                opts.append((f'-{ch}', args[i + 1]))
                i += 1
            else:
                return None
            break
        i += 1
    return opts, []


def parse(tokens: list) -> dict | None:
    """`{compose, verb, globals, opts, target, inner, renews}` for a docker / docker compose /
    docker-compose / podman command, or None when it cannot be read."""
    program = os.path.basename(tokens[0]) if tokens else ''
    args = list(tokens[1:])
    compose = program == 'docker-compose'
    if program in ('docker', 'podman') and args[:1] == ['compose']:
        compose, args = True, args[1:]
    elif program not in ('docker', 'podman', 'docker-compose'):
        return None
    out = {
        'compose': compose,
        'globals': [],
        'opts': [],
        'target': '',
        'inner': [],
        'renews': False,
    }
    if compose:
        read = _flags(args, _COMPOSE_VALUED, _COMPOSE_BOOL, frozenset('fp'))
        if read is None:
            return None
        out['globals'], args = read
    else:
        # Docker's own globals (`--context`, `-H`) aim it at another daemon: unreadable here.
        if args and args[0].startswith('-'):
            return None
    if not args:
        return None
    out['verb'], rest = args[0], args[1:]
    if out['verb'] in ('exec', 'run'):
        read = _flags(rest)
        if read is None:
            return None
        out['opts'], operands = read
        if not operands:
            return None
        out['target'], out['inner'] = operands[0], operands[1:]
    elif out['verb'] == 'up':
        out['renews'] = any(
            t == '--renew-anon-volumes' or (re.fullmatch(r'-[a-zA-Z]+', t) and 'V' in t)
            for t in rest
        )
    return out


def mounts(opts: list) -> list | None:
    """The HOST side of every mount, or None when one cannot be read."""
    out = []
    for name, value in opts:
        if name in ('-v', '--volume'):
            out.append(value.split(':', 1)[0])
        elif name == '--mount':
            parts = {}
            for p in value.split(','):
                k, eq, v = p.partition('=')
                parts[k.strip()] = v if eq else 'true'
            kind = parts.get('type', 'volume')
            source = parts.get('source') or parts.get('src') or ''
            if kind == 'volume':
                out.append(source.lstrip('/') or 'anonymous')
            elif kind == 'bind':
                if not source:
                    return None
                out.append(source)
            elif kind != 'tmpfs':
                return None
    return out


def compose_project_name(repo: str, project_id=None) -> str:
    """One compose project name per project, the same on every run: reruns reuse its containers,
    volumes and ports instead of starting a second set beside them (R439 §3)."""
    base = re.sub(r'[^a-z0-9]+', '-', os.path.basename(os.path.abspath(repo)).lower()).strip('-')
    tail = str(project_id) if project_id else hashlib.sha1(repo.encode()).hexdigest()[:6]
    return f'varic-{base or "project"}-{tail}'
