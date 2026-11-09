"""The classifier's tables. Data only; `classify.py` is the order they are read in.

Split from `classify.py` at the 500-line wall. Every addition to a RUN table is a step a
person stops being asked about, so keep them boring and short.
"""

from __future__ import annotations

import os
import re

# Absolute stop. Never executed, never offered as an ask -- printed for the human instead.
PRIVILEGE = frozenset({'sudo', 'doas', 'pkexec', 'runas', 'su'})

# The enumerated read-only set: (program, subcommand-or-None).
RUN_EXACT = {
    ('git', 'status'),
    ('git', 'rev-parse'),
    ('git', 'log'),
    ('git', 'diff'),
    ('git', 'show'),
    ('git', 'branch'),
    ('git', 'ls-files'),
    ('git', 'config'),
    ('git', 'ls-tree'),
    ('git', 'cat-file'),
    ('git', 'describe'),
    ('git', 'blame'),
    ('git', 'shortlog'),
    ('git', 'rev-list'),
    # Read-only subcommands of container runtimes: `docker run` is arbitrary code, but
    # `docker info` only reports.
    ('docker', 'info'),
    ('docker', 'ps'),
    ('docker', 'version'),
    ('podman', 'info'),
    ('podman', 'ps'),
    ('pg_isready', None),
    # `lsof -i :5432` answers "is that port taken, and by what". Read-only.
    ('lsof', None),
    # `df -h` answers "is the disk full". Read-only (R439: out of disk is named, not guessed).
    ('df', None),
    ('netstat', None),
    ('which', None),
    ('command', None),
    ('type', None),
    ('ls', None),
    ('cat', None),
    ('head', None),
    ('tail', None),
    ('wc', None),
    ('stat', None),
    ('file', None),
    ('test', None),
    ('pwd', None),
    ('true', None),
}

#: Container runtimes: machine-level, asked like an install. Their read-only subcommands
#: are named in RUN_EXACT and pass above that check.
CONTAINER_RUNTIMES = frozenset({'docker', 'podman', 'docker-compose', 'kubectl', 'helm'})

# Version probes: `<tool> --version` and friends, as the WHOLE command.
VERSION_FLAGS = frozenset({'--version', '-version', '-v', '-V', 'version', '--help', '-h'})

# Lockfile-driven dependency installs: the side effect that is the point of a setup, and it
# writes only into the project.
LOCKED_INSTALL = {
    ('npm', 'ci'),
    ('pnpm', 'install'),
    ('yarn', 'install'),
    ('bun', 'install'),
    ('uv', 'sync'),
    ('poetry', 'install'),
    ('bundle', 'install'),
    ('go', 'mod'),  # `go mod download` / `go mod verify`
    ('cargo', 'fetch'),
}

# Verbs that change history or the working tree. ALL git writes ask -- R376 says setup never
# silently commits or mutates the tree. On a laptop the worktree shares the person's `.git`.
GIT_WRITE = frozenset(
    {
        'commit',
        'push',
        'pull',
        'fetch',
        'merge',
        'rebase',
        'checkout',
        'switch',
        'reset',
        'clean',
        'stash',
        'cherry-pick',
        'revert',
        'tag',
        'am',
        'apply',
        'rm',
        'mv',
        'add',
        'restore',
        'worktree',
        'submodule',
        'remote',
        'gc',
        'prune',
        'filter-branch',
    }
)

# Machine installs. `nvm`/`asdf`/`mise` are here too: a version manager writing into $HOME is
# still a change to the machine, not to the project.
MACHINE_INSTALL = {
    ('brew', None),
    ('apt', None),
    ('apt-get', None),
    ('yum', None),
    ('dnf', None),
    ('pacman', None),
    ('apk', None),
    ('port', None),
    ('snap', None),
    ('choco', None),
    ('winget', None),
    ('nvm', None),
    ('asdf', None),
    ('mise', None),
    ('rustup', None),
    ('pipx', None),
    ('gem', None),
    ('conda', None),
    ('softwareupdate', None),
}

#: Flags that turn a project install into a MACHINE install. `npm install -g pnpm` put a
#: binary on a laptop for every project, and classified RUN until a live run did it.
GLOBAL_FLAGS = frozenset({'-g', '--global', '--location=global'})
#: Installers with no project-local mode at all.
ALWAYS_GLOBAL = frozenset(
    {
        ('cargo', 'install'),
        ('go', 'install'),
        ('gem', 'install'),
        ('pipx', 'install'),
        ('npm', 'link'),
        ('rustup', None),
    }
)

# Destructive verbs, wherever they appear in an argv. Re-confirmed by every human on every
# machine: approval belongs to the person whose database is about to be dropped.
DESTRUCTIVE_TOKENS = frozenset(
    {'dropdb', 'drop', 'truncate', 'flush', 'flushall', 'flushdb', 'prune', 'rmi', 'rmdir'}
)
#: Framework commands that throw a database's data away (R439, round 3): a reset is not a migrate.
DATA_RESET = re.compile(
    r'manage\.py\s+(?:migrate\s+\S+\s+zero|flush|reset_db)|django-admin\s+flush'
    r'|prisma\s+(?:migrate\s+reset|db\s+push\b[^\n]*--(?:force-reset|accept-data-loss))'
    r'|\b(?:rails|rake)\s+db:(?:drop|reset|schema:load|purge|migrate:reset)'
    r'|knex\s+migrate:rollback\b[^\n]*--all'
    r'|sequelize\S*\s+db:(?:drop|migrate:undo:all|seed:undo:all)'
    r'|typeorm\S*\s+schema:drop',
    re.I,
)
#: Paths whose loss is data, not build output: the root, system and user data folders.
DATA_PATH = re.compile(r'^(?:/|~.*|/(?:var/lib|data|srv|home|Users|root|etc|opt|usr)(?:/.*)?)$')
DESTRUCTIVE_SQL = re.compile(r'\b(drop|truncate|delete\s+from|alter\s+table)\b', re.I)

SHELL_META = re.compile(r'[;&|`$><\n]|\$\(|\|\|')
#: Programs for which shell punctuation in an argument still means something: a shell, or
#: something that hands its arguments to one. Everything else receives `$(x)` as a literal.
SHELLISH = frozenset(
    'sh bash zsh dash fish ksh env xargs eval exec nohup time watch ssh'.split()
    + 'node nodejs deno bun tsx ts-node python python2 python3 ruby perl php'.split()
)

#: Clients of a database SERVER. What they change lives on the machine, not in the folder
#: (found live: `psql -c "CREATE DATABASE ..."` made a database on the host unasked).
STATEFUL_CLIENTS = frozenset(
    {
        'psql',
        'mysql',
        'mariadb',
        'mongosh',
        'mongo',
        'redis-cli',
        'createdb',
        'dropdb',
        'createuser',
        'dropuser',
        'pg_restore',
        'mysqladmin',
        'cqlsh',
        'clickhouse-client',
    }
)
#: The clients a laptop may run unasked against a database ON THIS MACHINE when nothing in
#: the command reads as destructive. `pg_restore`, `mysqladmin` and the drop tools stay asks.
LOCAL_DB_CLIENTS = frozenset(
    {'psql', 'mysql', 'mariadb', 'mongosh', 'mongo', 'redis-cli', 'createdb', 'createuser'}
)
#: Anything in a database command that may remove or rewrite what is there. Substring match
#: on purpose (`dropDatabase()`, `FLUSHALL`, `DEL key`): a false ask is cheap here.
DB_DESTRUCTIVE = re.compile(
    r'drop|flush|truncate|delete|\bdel\b|unlink|remove|alter|reset|shutdown|--clean', re.I
)
#: Flags that name a database client's host (`-h db`, `-hdb`, `--host=db`); a URI argument
#: (`postgres://u@db/app`, redis `-u redis://db`) is read by its host wherever it appears.
DB_HOST_FLAGS = frozenset({'-h', '--host'})

#: (interpreter, flag) pairs that run a program handed to them AS A STRING, which no check in
#: the classifier can read (found live: refused `bash -c`, the agent used `node -e`).
INLINE_CODE = frozenset(
    {
        ('node', '-e'),
        ('node', '--eval'),
        ('node', '-p'),
        ('node', '--print'),
        ('python', '-c'),
        ('python3', '-c'),
        ('pypy', '-c'),
        ('ruby', '-e'),
        ('perl', '-e'),
        ('php', '-r'),
        ('sh', '-c'),
        ('bash', '-c'),
        ('zsh', '-c'),
        ('dash', '-c'),
        ('ksh', '-c'),
        ('fish', '-c'),
        ('deno', 'eval'),
        ('osascript', '-e'),
        ('lua', '-e'),
        ('Rscript', '-e'),
        ('swift', '-e'),
        ('expect', '-c'),
        ('julia', '-e'),
        ('julia', '--eval'),
        ('elixir', '-e'),
        ('elixir', '--eval'),
        ('bun', '-e'),
        ('bun', '--eval'),
        ('tsx', '-e'),
        ('tsx', '--eval'),
        ('ts-node', '-e'),
        ('ts-node', '--eval'),
        ('make', '--eval'),
        ('gmake', '--eval'),
    }
)
#: An interpreter's own short options: `(letters that hand it code, letters whose value
#: follows, long options that hand it code, letters after which its options are over)`. What
#: lets `inline_code` read a cluster (`-lc`, `-ne`), code glued to its flag (`-eunlink x`) and
#: the `=` form (`--eval=...`) the way the interpreter does.
_SHELL = ('c', 'oO', (), '')
_INLINE = {
    **dict.fromkeys(('sh', 'bash', 'zsh', 'dash', 'ksh'), _SHELL),
    'fish': ('cC', '', (), ''),
    'python': ('c', 'WXQ', (), 'm'),
    'python3': ('c', 'WXQ', (), 'm'),
    'pypy': ('c', 'WXQ', (), 'm'),
    'perl': ('eE', 'IMmFCDVx', (), ''),
    'ruby': ('e', 'IrEFCxKTW', (), ''),
    'node': ('ep', 'r', ('--eval', '--print'), ''),
    'php': ('rBRE', 'dczftS', (), ''),
    **dict.fromkeys(('nodejs', 'bun', 'tsx', 'ts-node'), ('ep', 'r', ('--eval', '--print'), '')),
    'osascript': ('e', 'ls', (), ''),
    'lua': ('e', 'l', (), ''),
    'Rscript': ('e', '', (), ''),
    'swift': ('e', '', (), ''),
    'expect': ('c', 'f', (), ''),
    'julia': ('eE', 'JCLp', ('--eval', '--print'), ''),
    'elixir': ('e', 'rS', ('--eval',), ''),
}
#: Programs whose every argument is a program: `eval rm -rf x`.
ALWAYS_INLINE = frozenset({'eval'})
#: `make --eval=...` is read wherever it stands: make takes options after its targets.
_INLINE_ANYWHERE = {'make': ('--eval=',), 'gmake': ('--eval=',)}
#: awk's program is always a string, and almost always harmless (`{print $1}`). What hands it a
#: shell is `system(...)`, a pipe (`print | "cmd"`, `"cmd" | getline`, `|&`) or `getline`.
AWKS = frozenset({'awk', 'gawk', 'mawk', 'nawk'})
_AWK_ESCAPES = ('system', 'getline', '|')
#: awk options whose value is the next word and is not program text (`-F '|'`, `-v a=b`).
_AWK_VALUED = frozenset('-F -v -f -i -l --field-separator --assign --file --include --load'.split())


def family(program: str) -> str:
    """An interpreter under a versioned name is that interpreter: `python3.12` and `pypy3` are
    read as `python` and `pypy`, so a table row covers every version of it."""
    if program in _INLINE:
        return program
    bare = program.rstrip('0123456789.')
    return bare if bare in _INLINE else program


def _awk_escapes(args: list) -> bool:
    """awk's program text reaches a shell. The text is `-e`/`--source` code, or else the first
    word that is not an option -- unless `-f` names a file, which `script_scan` reads."""
    texts, from_file, i = [], False, 0
    while i < len(args):
        t = args[i]
        if t in ('-e', '--source'):
            texts += args[i + 1 : i + 2]
        elif t.startswith(('--source=', '-e')):
            texts.append(t.partition('=')[2] or t[2:])
        elif not t.startswith('-') or t == '--':
            texts += [] if texts or from_file else args[i + (t == '--') :][:1]
            break
        from_file = from_file or t.startswith(('-f', '--file'))
        i += 2 if t in _AWK_VALUED or t in ('-e', '--source') else 1
    blob = ''.join(''.join(texts).split()).replace('||', '')
    return any(mark in blob for mark in _AWK_ESCAPES)


def sets_time(args) -> bool:
    """`touch -t/-d/-r/-A`: a file's timestamp set by hand rather than by writing it."""
    return any(
        t.startswith(('--date', '--reference'))
        or (t[:1] == '-' and t[1:2] != '-' and bool(set(t[1:]) & set('tdrA')))
        for t in (str(a) for a in args)
    )


def inline_code(program: str, args) -> bool:
    """`program` is handed a program as a string. The bare flag anywhere (`INLINE_CODE`), as
    always; and, among the interpreter's OWN options -- up to its script, `--`, or `-m` -- that
    flag in a cluster (`bash -lc`, `perl -ne`), glued to its code (`perl -eunlink x`,
    `python3 -cimport os`), in its capital form (`perl -E`) or its `=` form (`--eval=...`).
    A versioned name is its interpreter (`family`); `eval` always is; awk is when its program
    reaches a shell (`_awk_escapes`)."""
    args = [str(a) for a in args]
    program = family(program)
    if program in ALWAYS_INLINE or (program in AWKS and _awk_escapes(args)):
        return True
    if any((program, t) in INLINE_CODE for t in args):
        return True
    if any(t.startswith(_INLINE_ANYWHERE.get(program, ('\0',))) for t in args):
        return True
    letters, valued, longs, ends = _INLINE.get(program, ('', '', (), ''))
    skip = False
    for t in args if letters else ():
        if skip:
            skip = False
            continue
        if t == '--' or len(t) < 2 or t[0] not in '-+':
            return False
        if t.startswith('--'):
            if t.startswith(tuple(f'{name}=' for name in longs)):
                return True
            continue
        for i, ch in enumerate(t[1:], 1):
            if ch in letters and t[0] == '-':
                return True
            if ch in ends:
                return False
            if ch in valued:
                # Its value is the rest of this token, or the whole of the next.
                skip = i == len(t) - 1
                break
            if not ch.isalpha():
                break
    return False


#: Environment names that aim a container tool somewhere else: another daemon, another
#: context, another compose project or file. (`COMPOSE_PROFILES` picks services of this one.)
STEERS = re.compile(
    r'(?:DOCKER_HOST|DOCKER_CONTEXT|DOCKER_CONFIG|DOCKER_CERT_PATH|DOCKER_TLS_VERIFY'
    r'|COMPOSE_PROJECT_NAME|COMPOSE_FILE|COMPOSE_PROJECT_DIRECTORY|CONTAINER_HOST'
    r'|CONTAINER_CONNECTION)='
)

#: Where a container tool that IS the machine's lives. A path anywhere else -- the project,
#: the cwd, a temp folder -- is a file with its name.
TRUSTED_DIRS = (
    '/usr/local/bin',
    '/opt/homebrew/bin',
    '/usr/bin',
    '/bin',
    '/Applications/Docker.app/Contents/Resources/bin',
)


def machines_own(argv0: str) -> bool:
    """`argv0` names the machine's own tool: bare (`docker`), a path in `TRUSTED_DIRS`, or a
    link whose target is in one (`~/.local/bin/docker` -> Docker.app). A dangling link, and a
    path that only passes through a trusted folder (`/usr/bin/../../tmp/x`), are neither."""
    argv0 = str(argv0)
    if '/' not in argv0:
        return True
    if not os.path.isabs(argv0):
        return False
    if os.path.dirname(os.path.normpath(argv0)) in TRUSTED_DIRS:
        return True
    return os.path.exists(argv0) and os.path.dirname(os.path.realpath(argv0)) in TRUSTED_DIRS


#: Programs whose whole job is to reach the network. In a cage with no egress guard around it
#: they are asked about, as on a laptop: the box's own network is right there.
NETWORK_CLIENTS = frozenset(
    'curl wget nc ncat netcat socat telnet ssh scp sftp rsync ftp http https xh'.split()
)

#: Programs that signal a process by pid or name. On a laptop varic cannot tell the process is
#: this run's -- it may be the person's editor or database -- so they ask, in Auto too.
PROCESS_SIGNAL = frozenset({'kill', 'pkill', 'killall', 'fkill'})
#: Service managers' verbs that stop a service, and the npx tools that kill by port or name.
SERVICE_STOP = {'systemctl': {'stop', 'kill', 'restart'}, 'launchctl': {'kill', 'stop', 'bootout'},
                'npx': {'kill-port', 'fkill', 'fkill-cli'}}  # fmt: skip


def stops_process(program: str, args) -> bool:
    """`kill`/`pkill`/`killall`/`fkill`, `fuser -k`, `npx kill-port`, `systemctl stop`... Not
    `kill -l` (lists), `kill -0`/`-s 0` (is it alive?), or a kill of only this shell's jobs."""
    args = [str(a) for a in args]
    if program == 'kill':
        if args[:1] in (['-l'], ['-L'], ['-0']) or args[:2] in (['-s', '0'], ['-n', '0']):
            return False
        targets = [a for i, a in enumerate(args) if a[:1] != '-' and args[i - 1 : i] not in
                   (['-s'], ['-n'])]  # fmt: skip
        return not targets or not all(a[:1] == '%' or a == '$!' for a in targets)
    if program in SERVICE_STOP:
        return next((a for a in args if a[:1] != '-'), None) in SERVICE_STOP[program]
    if program in PROCESS_SIGNAL:
        return True
    return program == 'fuser' and any(
        t == '--kill' or (t[:1] == '-' and t[1:2] != '-' and 'k' in t[1:]) for t in args
    )


#: Programs that run the command after them: `(options that take a value, positional arguments
#: before the command)`. The wrapped command is what is classified -- `env sudo id` is sudo.
WRAPPERS = {
    'env': ({'-u', '--unset', '-C', '--chdir'}, 0),
    'nice': ({'-n', '--adjustment'}, 0),
    'nohup': (set(), 0),
    'timeout': ({'-s', '--signal', '-k', '--kill-after'}, 1),
    'xargs': ({'-I', '-i', '-n', '-P', '-L', '-l', '-s', '-d', '-E', '-e', '-a'}, 0),
    'command': (set(), 0),
    'exec': ({'-a'}, 0),
    'time': ({'-f', '--format', '-o', '--output'}, 0),
    'stdbuf': ({'-i', '-o', '-e'}, 0),
    'ionice': ({'-c', '-n', '-p', '-t'}, 0),
    'chroot': ({'--userspec', '--groups'}, 1),
    'setsid': (set(), 0),
    'taskset': (set(), 1),
    'caffeinate': ({'-t', '-w'}, 0),
    'unbuffer': (set(), 0),
    'flock': ({'-w', '-E', '--timeout'}, 1),
    'watch': ({'-n', '--interval', '-d'}, 0),
    'script': ({'-c', '-t'}, 0),
    # One binary under many names: `busybox sh -c ...` is `sh -c ...`.
    'busybox': (set(), 0),
    'toybox': (set(), 0),
}
#: `find` runs a command per match after one of these, up to `;` or `+`.
FIND_EXEC = frozenset({'-exec', '-execdir', '-ok', '-okdir'})

#: Commands that change the project's DECLARED dependencies: `{program: (manifest, verbs that
#: always do, verbs that do when handed a package)}`. Setup installs what the lockfile pins;
#: found live, an unlocked install then `npm install @clerk/nextjs@latest` made an
#: "incompatible source" out of a project that runs. Asked on both planes.
DEP_CHANGE = {
    'npm': (
        'package.json',
        {'uninstall', 'remove', 'rm', 'un', 'r', 'update', 'up', 'upgrade'},
        {'install', 'i', 'add', 'in', 'isntall'},
    ),
    'pnpm': (
        'package.json',
        {'add', 'remove', 'rm', 'un', 'uninstall', 'update', 'up', 'upgrade'},
        {'install', 'i'},
    ),
    'yarn': ('package.json', {'add', 'remove', 'upgrade', 'up', 'upgrade-interactive'}, set()),
    'bun': ('package.json', {'add', 'a', 'remove', 'rm', 'update'}, {'install', 'i'}),
    'poetry': ('pyproject.toml', {'add', 'remove', 'update'}, set()),
    'uv': ('pyproject.toml', {'add', 'remove'}, set()),
    'pipenv': ('Pipfile', {'uninstall', 'update', 'upgrade'}, {'install'}),
    'cargo': ('Cargo.toml', {'add', 'remove', 'update'}, set()),
    'go': ('go.mod', {'get'}, set()),
    'composer': ('composer.json', {'require', 'remove', 'update'}, set()),
    'bundle': ('Gemfile', {'add', 'remove', 'update'}, set()),
}
#: Package-manager flags that take a value, so the value is not read as a package name.
DEP_VALUED_FLAGS = frozenset(
    {'--prefix', '-C', '--dir', '--filter', '-F', '--registry', '--cache', '-w', '--workspace'}
    | {'--cwd', '--manifest-path', '--directory', '--project'}
)
