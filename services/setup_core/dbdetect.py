"""What database a project expects, read from the repository itself (R439 §7).

Setup has to make the database WORK -- up, database and user created, migrated, seeded -- and
only ever against a local one. Both halves need the same facts: which engine, where it is, what
it is called, and how the project migrates and seeds. `detect` reads them from what the project
already declares (a compose service, `.env.example`'s DATABASE_URL, Django settings, a Prisma
schema, Rails' database.yml); `facts_block` says them to the agent; `local` is the one bit that
decides whether any of it may run. A host varic cannot tell is local is treated as remote.

Stdlib leaf, shared: both planes read a repository the same way. Never reads a secret VALUE --
a password in a URL is dropped at parse time.
"""

from __future__ import annotations

import json
import os
import re
import urllib.parse

_SKIP = frozenset({'node_modules', '.git', '.venv', 'venv', 'dist', 'build', '.next', 'vendor'})
#: The project's own env files first: what it really points at outranks what it suggests.
_ENV_FILES = (
    '.env',
    '.env.local',
    '.env.development',
    '.env.example',
    '.env.sample',
    '.env.template',
    '.env.dist',
    '.env.local.example',
)
_COMPOSE = ('docker-compose.yml', 'docker-compose.yaml', 'compose.yml', 'compose.yaml')
_SCHEMES = {
    'postgres': 'postgres',
    'postgresql': 'postgres',
    'mysql': 'mysql',
    'mariadb': 'mysql',
    'mongodb': 'mongo',
    'redis': 'redis',
    'sqlite': 'sqlite',
    # Prisma's `file:./dev.db`: a file on disk is SQLite, local by definition.
    'file': 'sqlite',
}
_IMAGES = (
    ('postgres', 'postgres'),
    ('postgis', 'postgres'),
    ('mysql', 'mysql'),
    ('mariadb', 'mysql'),
    ('mongo', 'mongo'),
    ('redis', 'redis'),
)
_PORTS = {'postgres': 5432, 'mysql': 3306, 'mongo': 27017, 'redis': 6379}
_DJANGO = {'postgresql': 'postgres', 'postgis': 'postgres', 'mysql': 'mysql', 'sqlite3': 'sqlite'}
_LOCAL = frozenset({'localhost', '127.0.0.1', '::1'})


def _read(root: str, rel: str) -> str:
    try:
        with open(os.path.join(root, rel), encoding='utf-8', errors='replace') as fh:
            return fh.read(200_000)
    except OSError:
        return ''


def _find(root: str, name: str, depth: int = 3) -> str:
    """The shallowest `name` under `root`, as a relative path, or ''."""
    for here, dirs, files in os.walk(root):
        rel = os.path.relpath(here, root)
        level = 0 if rel == '.' else rel.count(os.sep) + 1
        dirs[:] = sorted(d for d in dirs if d not in _SKIP and not d.startswith('.'))
        if level >= depth:
            dirs[:] = []
        if name in files:
            return os.path.normpath(os.path.join(rel, name))
    return ''


def _from_url(url: str) -> dict:
    u = urllib.parse.urlsplit(url.strip().strip('"\''))
    engine = _SCHEMES.get(u.scheme.split('+')[0])
    if not engine:
        return {}
    try:
        port = u.port
    except ValueError:
        port = None
    return {
        'engine': engine,
        'host': u.hostname or '',
        'port': port or _PORTS.get(engine) or 0,
        'name': u.path.lstrip('/'),
        'user': urllib.parse.unquote(u.username or ''),
    }


def _compose(text: str) -> tuple[dict, list]:
    """`(facts, service names)` from a compose file, read loosely: no YAML parser in the stdlib."""
    services, facts, current = [], {}, ''
    in_services = False
    for line in text.splitlines():
        if re.match(r'^services:\s*$', line):
            in_services = True
            continue
        if in_services and re.match(r'^\S', line):
            in_services = False
        m = re.match(r'^  ([A-Za-z0-9_.-]+):\s*$', line) if in_services else None
        if m:
            current = m.group(1)
            services.append(current)
            continue
        image = re.match(r'^\s+image:\s*["\']?([^\s"\']+)', line)
        if image and not facts:
            name = image.group(1).split('/')[-1].split(':')[0]
            engine = next((e for key, e in _IMAGES if name.startswith(key)), '')
            if engine:
                facts = {'engine': engine, 'host': 'localhost', 'service': current}
                facts['port'] = _PORTS.get(engine, 0)
        for key, field in (
            ('POSTGRES_DB', 'name'),
            ('POSTGRES_USER', 'user'),
            ('MYSQL_DATABASE', 'name'),
            ('MYSQL_USER', 'user'),
        ):
            env = re.match(rf'^\s+-?\s*{key}\s*[:=]\s*["\']?([^\s"\'$]+)', line)
            if env and facts and not facts.get(field):
                facts[field] = env.group(1)
    return facts, services


def _django(root: str) -> dict:
    settings = _find(root, 'settings.py', 4)
    text = _read(root, settings) if settings else ''
    m = re.search(r'django\.db\.backends\.(\w+)', text)
    if not m:
        return {}
    out = {'engine': _DJANGO.get(m.group(1), m.group(1)), 'source': settings}
    for key, field in (('NAME', 'name'), ('USER', 'user'), ('HOST', 'host'), ('PORT', 'port')):
        lit = re.search(rf'["\']{key}["\']\s*:\s*["\']([^"\']*)["\']', text)
        if lit:
            out[field] = lit.group(1)
    if not re.search(r'["\']HOST["\']\s*:', text):
        # No HOST at all is libpq's default: the local socket.
        out['host'] = 'localhost'
    return out


def _commands(root: str) -> tuple[list, list]:
    """`(migrate, seed)`: how the project itself migrates and seeds, as argv lists."""
    migrate, seed = [], []
    if os.path.exists(os.path.join(root, 'manage.py')) or _find(root, 'manage.py', 2):
        where = _find(root, 'manage.py', 2) or 'manage.py'
        migrate.append(['python', where, 'migrate'])
        cmd = _find(root, 'seed.py', 5)
        if '/management/commands/' in f'/{cmd}':
            seed.append(['python', where, 'seed'])
    if _find(root, 'schema.prisma', 3):
        migrate.append(['npx', 'prisma', 'migrate', 'deploy'])
    try:
        pkg = json.loads(_read(root, 'package.json') or '{}')
    except ValueError:
        pkg = {}
    if isinstance(pkg.get('prisma'), dict) and pkg['prisma'].get('seed'):
        seed.append(['npx', 'prisma', 'db', 'seed'])
    for name in (pkg.get('scripts') or {}) if isinstance(pkg.get('scripts'), dict) else {}:
        if re.fullmatch(r'(db[:_-])?migrate(:\w+)?', name):
            migrate.append(['npm', 'run', name])
        elif re.fullmatch(r'(db[:_-])?seed(:\w+)?', name):
            seed.append(['npm', 'run', name])
    if os.path.exists(os.path.join(root, 'bin', 'rails')):
        migrate.append(['bin/rails', 'db:prepare'])
    if os.path.exists(os.path.join(root, 'alembic.ini')):
        migrate.append(['alembic', 'upgrade', 'head'])
    return migrate, seed


#: The hosts that are this machine. NOT 0.0.0.0 or host.docker.internal: from a client those
#: reach whatever database the owner already runs, which is theirs (R439 §7).
_THIS_MACHINE = frozenset({'localhost', '127.0.0.1', '::1'})
_HOST_ENV = ('PGHOST', 'MYSQL_HOST', 'REDIS_HOST', 'MONGO_HOST')
_URL_ENV = ('DATABASE_URL', 'REDIS_URL', 'MONGO_URL', 'MONGODB_URI')


def _url_host(url: str) -> str:
    try:
        return urllib.parse.urlsplit(url.strip().strip('"\'')).hostname or ''
    except ValueError:
        return '?'


def _hosts(tokens: list, env: dict) -> list | None:
    """Every host a database command names -- flags, URLs, libpq `host=`, then its env. None when
    it names one varic cannot resolve (`service=`, `PGSERVICE`)."""
    hosts: list = []
    for i, t in enumerate(tokens[1:], 1):
        if t in ('-h', '--host') and i + 1 < len(tokens):
            hosts.append(tokens[i + 1])
        elif t.startswith('--host='):
            hosts.append(t.split('=', 1)[1])
        elif t.startswith('-h') and len(t) > 2 and not t.startswith('--'):
            hosts.append(t[2:])
        elif '://' in t:
            hosts.append(_url_host(t))
        elif re.search(r'(?:^|\s)service=', t):
            return None
        else:
            hosts += re.findall(r'(?:^|\s)host=(\S+)', t)
    if hosts:
        return hosts
    if env.get('PGSERVICE'):
        return None
    hosts = [str(env[n]) for n in _HOST_ENV if env.get(n)]
    return hosts + [_url_host(str(env[n])) for n in _URL_ENV if env.get(n)]


def is_local_db(argv, env: dict | None = None) -> bool:
    """True only when every host a database command reaches is PROVABLY this machine: its
    flags, URLs and libpq `host=`, an `env X=... cmd` prefix, then `env` (the environment the
    command runs in). No host at all is the local socket. Anything unknown is not local."""
    tokens = [str(a) for a in argv or []]
    env = dict(env or {})
    while tokens and os.path.basename(tokens[0]) == 'env':
        tokens = tokens[1:]
        while tokens and ('=' in tokens[0] or tokens[0].startswith('-')):
            name, eq, value = tokens.pop(0).partition('=')
            if eq:
                env[name] = value
    hosts = _hosts(tokens, env)
    if hosts is None:
        return False
    return all(h.startswith('/') or h.strip('[]').lower() in _THIS_MACHINE for h in hosts)


def is_local(host: str, services=()) -> bool:
    """A host this setup brings up or this machine: loopback, a socket, a compose service."""
    host = (host or '').strip().lower()
    return host in _LOCAL or host.startswith('/') or host in {s.lower() for s in services}


def detect(root: str, env: dict | None = None) -> dict | None:
    """The project's database facts, or None when it declares none. `env` is the project's
    stored environment (its secrets): a DATABASE_URL there is where it really points."""
    facts: dict = {}
    sources: list = []

    def merge(found: dict, source: str) -> None:
        if not found or (facts and found.get('engine') not in (None, facts.get('engine'))):
            return
        sources.append(source)
        for k, v in found.items():
            if v and not facts.get(k):
                facts[k] = v

    services: list = []

    def url(value: str, source: str) -> None:
        # A URL varic cannot read is not a database it can call local (R439 §7).
        merge(
            _from_url(value) or {'engine': 'unknown', 'host': 'an unreadable DATABASE_URL'}, source
        )

    if (env or {}).get('DATABASE_URL'):
        url(str(env['DATABASE_URL']), 'the project environment')
    for name in _ENV_FILES:
        m = re.search(r'^\s*DATABASE_URL\s*=\s*(\S+)', _read(root, name), re.M)
        if m:
            url(m.group(1), name)
            break
    for name in _COMPOSE:
        text = _read(root, name)
        if text:
            found, services = _compose(text)
            merge(found, name)
            break
    django = _django(root)
    merge({k: v for k, v in django.items() if k != 'source'}, django.get('source', ''))
    prisma = _find(root, 'schema.prisma', 3)
    m = re.search(r'provider\s*=\s*"(postgresql|mysql|mongodb|sqlite)"', _read(root, prisma or ''))
    if m:
        merge({'engine': _SCHEMES[m.group(1)]}, prisma)
    yml = _read(root, os.path.join('config', 'database.yml'))
    m = re.search(r'adapter:\s*(postgresql|mysql2|sqlite3)', yml)
    if m:
        engine = {'postgresql': 'postgres', 'mysql2': 'mysql', 'sqlite3': 'sqlite'}[m.group(1)]
        name = re.search(r'database:\s*(\S+_development)', yml)
        merge({'engine': engine, 'name': name.group(1) if name else ''}, 'config/database.yml')
    if not facts.get('engine'):
        return None
    migrate, seed = _commands(root)
    facts.setdefault('host', '')
    facts['port'] = int(facts.get('port') or _PORTS.get(facts['engine'], 0))
    facts['local'] = facts['engine'] == 'sqlite' or is_local(facts['host'], services)
    facts['source'] = ', '.join(sources)
    facts['migrate'] = migrate
    facts['seed'] = seed
    return facts


def facts_block(facts: dict | None) -> str:
    """The database facts as the agent reads them, with what it must do about them."""
    if not facts:
        return ''
    where = f'{facts.get("host") or "localhost"}:{facts.get("port")}'
    lines = [
        f'Database facts varic read from the repository ({facts["source"]}):',
        f'- {facts["engine"]} at {where}'
        + (f' (compose service `{facts["service"]}`)' if facts.get('service') else '')
        + (f', database `{facts["name"]}`' if facts.get('name') else '')
        + (f', user `{facts["user"]}`' if facts.get('user') else ''),
    ]
    for label in ('migrate', 'seed'):
        if facts.get(label):
            lines.append(f'- {label}: ' + '; '.join(f'`{" ".join(c)}`' for c in facts[label]))
    if not facts['local']:
        lines.append(
            f'{where} is NOT this machine, and varic cannot tell it is a dev database. Do not '
            'create a database or a user, run migrations or seeds, or create accounts against '
            'it -- say so, and ask them for a local one (`ask_user`).'
        )
        return '\n'.join(lines)
    lines.append(
        'Make the database work, in this order: bring it up (the compose service when there is '
        'one -- that needs no question of yours), create the database and its user if they are '
        'missing, run the migrations, then the seed. Read the database log when a step fails. '
        'Only against this local database. While this project has its own compose database, '
        'never switch to a database that was already running on the machine: if its port is '
        "taken, free or remap the port and keep using the project's own."
    )
    return '\n'.join(lines)


def remote(facts: dict | None) -> str:
    """Why nothing may be created against this database, or ''. Refused only for a network
    database varic cannot prove is local, or a DATABASE_URL it cannot read (R439 §7)."""
    if facts is None:
        # Nothing declared: a framework's default is a file database (Django's db.sqlite3).
        return ''
    if not facts.get('local'):
        host = facts.get('host') or 'a host it does not name'
        return f"the project's database ({host}) is not on this machine"
    return ''


#: Commands that create, migrate, seed or put accounts in a database.
_TOUCHES_DB = re.compile(
    r'(?:manage\.py|django-admin|-m\s+django)\s+(?:migrate|loaddata|flush|createsuperuser|seed\w*|dbshell|shell\s+(?:-c|--command))'
    r'|prisma\s+(?:migrate|db\s+(?:seed|push))'
    r'|\b(?:rails|rake)\s+db:'
    r'|alembic\s+upgrade'
    r'|sequelize\S*\s+db:'
    r'|knex\s+(?:migrate|seed)'
    r'|typeorm\S*\s+migration'
    r'|\b(?:npm|yarn|pnpm|bun)\s+(?:run\s+)?(?:db[:_-])?(?:migrate|seed)\S*'
)


def refusal(argv, facts: dict | None, root: str = '') -> str:
    """Why a command that creates, migrates or seeds may not run against this database, or ''.
    A package script or Make target is judged by what it runs."""
    from setup_core.project_scripts import body

    text = ' '.join(str(a) for a in argv or []) + '\n' + body(argv, root)
    if not _TOUCHES_DB.search(text):
        return ''
    why = remote(facts)
    return (
        f'varic will not run this: {why}. Migrations, seeds and test accounts run only against a '
        'database varic can prove is local.'
        if why
        else ''
    )
