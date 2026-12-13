"""What one yes covers (R439 §2), and what no yes and no Auto ever covers.

AN ALLOWLIST. A kind of action (`containers`, `install:jq`, `runtime:Node 20`, `db-local:postgres`)
covers only verbs known to be safe for setup to repeat: starting, building, pulling and reading
this project's own containers; installing a named tool; a local database's non-destructive
client. Everything else -- removing or stopping containers, pruning, pushing, logging in,
another compose project, inline code, a git write, a destructive database command, a write
outside the project folder, a database varic cannot prove is local -- is keyed by its EXACT
command and `always_asks`: asked every time, in Auto too. A denylist was walked around every
time one was written here.

Stdlib leaf, shared: both planes decide the same way.
"""

from __future__ import annotations

import os
import re

from setup_core import ask_keys, netguard
from setup_core.classify import (
    _reaches_outside,
    dependency_change,
    is_destructive,
    nested,
    steered,
    unwrap,
)
from setup_core.classify_rules import (
    ALWAYS_GLOBAL,
    CONTAINER_RUNTIMES,
    DATA_RESET,
    DB_DESTRUCTIVE,
    GLOBAL_FLAGS,
    MACHINE_INSTALL,
    SHELLISH,
    STATEFUL_CLIENTS,
    inline_code,
    machines_own,
    sets_time,
    stops_process,
)
from setup_core.container_argv import mounts, parse
from setup_core.dbdetect import is_local_db
from setup_core.project_scripts import body as script_body

#: A version manager's argument is a version of THIS: `nvm install 22` installs Node 22.
MANAGES = {'nvm': 'Node', 'pyenv': 'Python', 'rbenv': 'Ruby', 'rustup': 'Rust'}
_ENGINES = {
    'psql': 'postgres',
    'createdb': 'postgres',
    'createuser': 'postgres',
    'pg_restore': 'postgres',
    'mysql': 'mysql',
    'mariadb': 'mysql',
    'mysqladmin': 'mysql',
    'mongosh': 'mongo',
    'mongo': 'mongo',
    'redis-cli': 'redis',
}
#: What a `containers` yes covers: this project's compose, and reading or building.
COMPOSE_SAFE = frozenset(
    {'up', 'build', 'pull', 'start', 'restart', 'logs', 'ps', 'config', 'images', 'exec'}
)
DOCKER_SAFE = frozenset({'ps', 'logs', 'info', 'version', 'images', 'inspect', 'pull', 'build'})
#: `docker network <these>` only look. `create` is covered in its plain form alone
#: (`docker network create NAME`): a driver or an option is a different network.
NETWORK_LOOKS = frozenset({'ls', 'list', 'inspect'})
#: The long spellings of `docker ps`, `docker images` and `docker inspect`: they only look.
GROUP_LOOKS = {
    'container': frozenset({'ls', 'list', 'ps', 'inspect', 'logs'}),
    'image': frozenset({'ls', 'list', 'inspect'}),
    'volume': frozenset({'ls', 'list', 'inspect'}),
}
#: Compose flags that take a value, so the verb is found after them.
_COMPOSE_VALUED = frozenset(
    {'-f', '--file', '--profile', '--env-file', '--project-directory', '--ansi', '--progress'}
)
_OTHER_PROJECT = ('-p', '--project-name')
#: Programs whose job is writing a file: an argument outside the folder is a write there.
#: Inline code that says it deletes: never the recommended answer.
_SAYS_DELETE = re.compile(
    r'\b(?:rm|rmdir|dropdb|drop|truncate|delete|prune|flushall|shred|down|kill)\b', re.I
)
_WRITERS = frozenset(
    'cp mv tee ln install rsync touch mkdir chmod chown dd truncate rm rmdir unlink'.split()
)


def what(program: str, args: list) -> str:
    """What an installer is installing: its package arguments, or the tool itself."""
    names = [a for a in args if not a.startswith('-')]
    if names and names[0] in ('install', 'add', 'i', 'upgrade', 'use'):
        names = names[1:]
    if program in MANAGES:
        return ' '.join([MANAGES[program], *names[:1]])
    return ', '.join(names[:3]) or program


def internal(tokens: list) -> bool:
    return any(
        netguard.reaches_internal(t.partition('=')[2] if t.startswith('-') else t)[1]
        for t in tokens[1:]
    )


#: `docker run`/`exec` options that reach past the container: the host's namespaces, devices,
#: extra privilege, another container's volumes.
_HOST_NS = frozenset({'--pid', '--network', '--net', '--ipc', '--uts', '--userns', '--cgroupns'})
_ESCAPES = frozenset(
    {'--privileged', '--cap-add', '--device', '--security-opt', '--volumes-from', '--gpus'}
)


def _host_path_ok(source: str, root: str) -> bool:
    """A mount source: a named volume, or a path inside the project -- never the socket."""
    if 'docker.sock' in source:
        return False
    if not source.startswith(('/', '.', '~')):
        return True
    return not source.startswith('..') and not _reaches_outside(source, root)


def _inner_asks(inner: list, env: dict, root: str = '') -> bool:
    """What a container runs, judged like a command on the host -- except that where it
    writes is the container's, and its database is this project's compose one (R439 §2)."""
    if not inner:
        return False
    for c in [inner, *unwrap(inner)[1]]:
        program = os.path.basename(c[0]) if c else ''
        if not c:
            continue
        if inline_code(program, c[1:]):
            return True
        if _destroys(c, root) or dependency_change(c) or program in CONTAINER_RUNTIMES:
            return True
        if program in STATEFUL_CLIENTS and any(
            t in ('-f', '--file') or t.startswith('--file=') for t in c[1:]
        ):
            return True
        if program == 'git':
            return True
    return False


def _container_safe(tokens: list, root: str, env: dict | None = None) -> bool:
    """Covered by a `containers` yes: this project's compose, or docker reading and building;
    a `run`/`exec` whose options stay in the container and whose command is safe inside it."""
    read = parse(tokens)
    if read is None or read['renews']:
        return False
    for name, value in read['globals']:
        if name in ('-p', '--project-name'):
            return False
        if name in ('-f', '--file', '--project-directory') and (
            not value or value.startswith('..') or _reaches_outside(value, root)
        ):
            return False
    verb = read['verb']
    if verb == 'network' and not read['compose']:
        rest = tokens[tokens.index('network') + 1 :]
        if rest[:1] == ['create']:
            return len(rest) == 2 and not rest[1].startswith('-')
        return bool(rest) and rest[0] in NETWORK_LOOKS
    if verb in GROUP_LOOKS and not read['compose']:
        rest = tokens[tokens.index(verb) + 1 :]
        return bool(rest) and rest[0] in GROUP_LOOKS[verb]
    if verb not in (COMPOSE_SAFE | {'run'} if read['compose'] else DOCKER_SAFE | {'run', 'exec'}):
        return False
    if verb not in ('run', 'exec'):
        return True
    for name, value in read['opts']:
        if name in _ESCAPES or (name in _HOST_NS and value == 'host'):
            return False
    sources = mounts(read['opts'])
    if sources is None or not all(_host_path_ok(src, root) for src in sources):
        return False
    return not _inner_asks(read['inner'], dict(env or {}), root)


#: Container words that take something away or halt it: never recommended, never covered.
_ENDS = frozenset('rm rmi remove prune down kill stop pause unpause disconnect'.split())


def _destroys(c: list, root: str = '') -> bool:
    """Deletes or rewrites what is there: never recommended, never covered."""
    program = os.path.basename(c[0])
    words = [t.lower() for t in c[1:]]
    if is_destructive(c) or DATA_RESET.search(script_body(c, root)):
        return True
    if program in STATEFUL_CLIENTS and DB_DESTRUCTIVE.search(' '.join(c[1:])):
        return True
    if program in ('docker', 'podman', 'docker-compose'):
        read = parse(c)
        if read and (read['renews'] or (read['inner'] and _destroys(read['inner']))):
            return True
        if _ENDS & set(words):
            return True
    if inline_code(program, c[1:]):
        # The program is a string varic cannot read; what it plainly says it deletes, it does.
        return bool(_SAYS_DELETE.search(' '.join(c[1:])))
    if program == 'git':
        sub = next((w for w in words if not w.startswith('-')), '')
        return sub in ('reset', 'clean', 'push', 'checkout', 'restore', 'filter-branch') or (
            sub in ('branch', 'stash') and bool({'-d', '-D', '--delete', 'drop', 'clear'} & set(c))
        )
    return False


def _one_asks(c: list, root: str, env: dict) -> bool:
    program = os.path.basename(c[0])
    args = c[1:]
    if program in STATEFUL_CLIENTS:
        # Where it connects is `is_local_db`'s question: a loopback host is not the network.
        return _destroys(c) or not is_local_db(c, env)
    if _destroys(c, root) or internal(c) or dependency_change(c):
        return True
    if program in CONTAINER_RUNTIMES:
        # A path is a file with docker's name (`./docker`), not the machine's docker.
        return not machines_own(c[0]) or not _container_safe(c, root, env)
    if inline_code(program, args) or (program == 'touch' and sets_time(args)):
        return True
    if stops_process(program, args):
        return True
    if program == 'git':
        sub = next((a for a in args if not a.startswith('-')), '')
        return sub not in ('status', 'log', 'diff', 'show', 'rev-parse', 'ls-tree', 'ls-files')
    if program in _WRITERS:
        return any(_reaches_outside(a.partition('=')[2] or a, root) for a in args if a != '--')
    return False


def always_asks(argv, *, root: str = '', env: dict | None = None) -> bool:
    """A command no earlier yes covers and Auto never runs unasked (R372, R439). `root` is the
    project folder, `env` the environment its commands see (`PGHOST`, `DATABASE_URL`)."""
    tokens = [str(a) for a in argv or []] if not isinstance(argv, str) else str(argv).split()
    if not tokens:
        return True
    env = dict(env or {})
    commands = nested(tokens)
    wrapper = os.path.basename(tokens[0])
    if steered(tokens):
        return True
    if wrapper == 'env' and any(
        os.path.basename(c[0]) in STATEFUL_CLIENTS for c in commands[1:] if c
    ):
        return not is_local_db(tokens, env)
    if wrapper in SHELLISH and len(commands) > 1 and wrapper != 'env':
        return True
    return any(_one_asks(c, root, env) for c in commands if c)


def grant_key(argv, *, root: str = '', env: dict | None = None) -> str:
    """The KIND of action a yes covers for the rest of the run. What always asks is keyed by
    its exact command, so no earlier yes can cover it. A command never grants as one of
    Varic's own cards (`ask_keys`): `env repo-image:7` would otherwise answer as one."""
    key = _kind(argv, root=root, env=env)
    return f'cmd:{key}' if ask_keys.never_auto(key) else key


def _kind(argv, *, root: str = '', env: dict | None = None) -> str:
    tokens = [str(a) for a in argv or []] if not isinstance(argv, str) else str(argv).split()
    exact = ' '.join(tokens)
    if not tokens or always_asks(tokens, root=root, env=env):
        return exact
    inners = unwrap(tokens)[1]
    if len(inners) == 1:
        return grant_key(inners[0], root=root, env=env)
    if inners:
        return exact
    program = os.path.basename(tokens[0])
    args = tokens[1:]
    sub = next((a for a in args if not a.startswith('-')), None)
    if program in STATEFUL_CLIENTS:
        # A database this run can prove is local, doing nothing destructive: one yes per engine.
        return f'db-local:{_ENGINES.get(program, program)}'
    if program in MANAGES and sub in ('install', 'use'):
        return f'runtime:{what(program, args)}'
    if (program, None) in MACHINE_INSTALL or (program, sub) in MACHINE_INSTALL:
        return f'install:{what(program, args)}'
    if (
        (program, sub) in ALWAYS_GLOBAL
        or (program, None) in ALWAYS_GLOBAL
        or any(t in GLOBAL_FLAGS for t in args)
    ):
        return f'global:{what(program, args)}'
    if program in CONTAINER_RUNTIMES:
        return 'containers'
    if program == 'open' and '-a' in args and args.index('-a') + 1 < len(args):
        return f'start-app:{args[args.index("-a") + 1]}'
    return exact


def _arg(a: str) -> str:
    return a.partition('=')[2] if a.startswith('-') else a


def _mounts_host(c: list, root: str) -> bool:
    """A container given a host folder outside the project -- the disk, HOME, an ancestor of
    it (`/Users`), anything in it: never the recommended yes."""
    read = parse(c) if os.path.basename(c[0]) in CONTAINER_RUNTIMES else None
    sources = (mounts(read['opts']) or []) if read else []
    return any(
        s.startswith(('/', '~')) and (not root or _reaches_outside(s, root)) for s in sources
    )


def writes_outside(argv, root: str) -> bool:
    """A program whose job is writing a file, handed a path outside the project."""
    tokens = [str(a) for a in argv or []]
    for c in [tokens, *unwrap(tokens)[1]]:
        if (
            c
            and os.path.basename(c[0]) in _WRITERS
            and any(_reaches_outside(a.partition('=')[2] or a, root) for a in c[1:] if a != '--')
        ):
            return True
    return False


def recommends(argv, *, root: str = '') -> str:
    """The card's one-click answer: 'no' when the command deletes or rewrites data, reaches the
    network the machine sits on (on a cloud VM that is where its credentials live) or changes
    the project's declared dependencies (the lockfile is the project's answer), else 'yes'."""
    tokens = [str(a) for a in argv or []] if not isinstance(argv, str) else []
    commands = nested(tokens)
    refuse = (
        bool(steered(tokens))
        or any(
            _destroys(c, root)
            or (os.path.basename(c[0]) in CONTAINER_RUNTIMES and not machines_own(c[0]))
            or internal(c)
            or dependency_change(c)
            or _mounts_host(c, root)
            # Outside the project (a path, a remote host): the card's answer is no.
            or (root and any(_reaches_outside(_arg(a), root) for a in c[1:]))
            for c in commands
            if c
        )
    )
    return 'no' if refuse else 'yes'
