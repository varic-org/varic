"""How this repository makes a user, read from its files, for the test login setup signs in with.

An app behind a sign-in is proven by signing in (`login_ok`), and that needs an account. The
agent used to improvise one (`shell_plus -c "..."`, a new spelling each try, each a new
question) while the repository already said how: the README's `createsuperuser`, a
`create_test_user` command, a seed script. So Varic reads those first and hands the agent the
order to try them in: the README's own words, the project's own command, the framework's
standard one, and last the app's own sign-up (`login_ok`'s `signup_url`, which Varic drives).

Stdlib leaf, shared by both planes. Reads files only.
"""

from __future__ import annotations

import json
import os
import re

_CREATE = re.compile(
    r'createsuperuser|create_?super_?user|create[-_]?(?:test[-_]?)?(?:admin|user|account)'
    r'|db:seed|prisma db seed|make:user|user:create|npm run seed',
    re.I,
)
#: A script or command NAMED for making an account (not every name containing "user").
_NAMED = r'(?:create|make|add)[-_:]?(?:test[-_]?)?(?:admin|user|superuser|account)s?'
_SCRIPT = re.compile(rf'^(?:{_NAMED}|(?:db:)?seed(?::\w+)?)$', re.I)
_COMMAND = re.compile(rf'^(?:{_NAMED}|createsuperuser)$', re.I)
_SKIP = frozenset({'node_modules', '.git', '.venv', 'venv', 'dist', 'build', '.next', 'vendor'})
_DOCS = ('README.md', 'README.rst', 'README', 'CONTRIBUTING.md', 'docs')


def _read(path: str, limit: int = 200_000) -> str:
    try:
        with open(path, encoding='utf-8', errors='replace') as fh:
            return fh.read(limit)
    except OSError:
        return ''


def _command(line: str) -> str:
    """The command part of a documentation line: no prompt, no backticks, no `(sudo)`."""
    text = line.strip().strip('`').strip()
    text = re.sub(r'^(?:[-*>]\s*|\d+\.\s*)', '', text).strip('`').strip()
    text = re.sub(r'^\$\s*|\(sudo\)\s*|^sudo\s+', '', text).strip()
    return text[:200]


def readme_lines(root: str) -> list:
    """Lines of the README and docs that create a user or seed one, as commands."""
    files = []
    for name in _DOCS:
        path = os.path.join(root, name)
        if os.path.isdir(path):
            files += sorted(os.path.join(path, n) for n in os.listdir(path) if n.endswith('.md'))[
                :20
            ]
        elif os.path.isfile(path):
            files.append(path)
    out: list = []
    for path in files:
        for line in _read(path).splitlines():
            # Only what reads as a command: a code span, or a shell line.
            spans = re.findall(r'`([^`]+)`', line) or (
                [line] if re.match(r'^\s*\$\s', line) else []
            )
            for span in spans:
                cmd = _command(span)
                if _CREATE.search(cmd) and len(cmd) < 160 and cmd not in out:
                    out.append(cmd)
    return out[:6]


def project_commands(root: str) -> list:
    """The repository's own account commands: package.json scripts, Makefile targets, Django
    management commands whose name says they make a user or seed."""
    out: list = []
    try:
        scripts = json.loads(_read(os.path.join(root, 'package.json')) or '{}').get('scripts') or {}
    except ValueError:
        scripts = {}
    out += [f'npm run {name}' for name in scripts if _SCRIPT.search(name)]
    for line in _read(os.path.join(root, 'Makefile')).splitlines():
        m = re.match(r'^([A-Za-z0-9_.-]+):', line)
        if m and _SCRIPT.search(m.group(1)):
            out.append(f'make {m.group(1)}')
    if os.path.isfile(os.path.join(root, 'manage.py')):
        for here, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in _SKIP and not d.startswith('.')]
            if here.endswith(os.path.join('management', 'commands')):
                for name in sorted(files):
                    stem = name[:-3]
                    if name.endswith('.py') and _COMMAND.match(stem):
                        rel = os.path.relpath(os.path.join(here, name), root)
                        out.append(f'python manage.py {stem}  ({rel})')
    return out[:8]


def django_user(root: str) -> dict:
    """The custom user model's USERNAME_FIELD and REQUIRED_FIELDS, when the project has one."""
    for here, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in _SKIP and not d.startswith('.')]
        for name in files:
            if name != 'models.py':
                continue
            text = _read(os.path.join(here, name), 1_000_000)
            if 'AbstractBaseUser' not in text and 'AbstractUser' not in text:
                continue
            field = re.search(r'USERNAME_FIELD\s*=\s*["\'](\w+)', text)
            req = re.search(r'REQUIRED_FIELDS\s*=\s*\[([^\]]*)\]', text)
            if field or req:
                return {
                    'username_field': field.group(1) if field else 'username',
                    'required': re.findall(r'["\'](\w+)["\']', req.group(1)) if req else [],
                }
    return {}


def standard(root: str) -> str:
    """The framework's own way to make a user, or ''."""
    has = lambda *p: os.path.exists(os.path.join(root, *p))  # noqa: E731
    if has('manage.py'):
        info = django_user(root)
        field = info.get('username_field', 'username')
        flags = ' '.join(f'--{f}=Varic' for f in info.get('required', []) if f != 'email')
        env = 'DJANGO_SUPERUSER_PASSWORD'
        env += ', DJANGO_SUPERUSER_EMAIL' if field == 'email' else ', DJANGO_SUPERUSER_USERNAME'
        if 'email' in info.get('required', []) or field != 'email':
            env += ', DJANGO_SUPERUSER_EMAIL'
        return (
            f'`python manage.py createsuperuser --noinput {flags}`'.replace(' `', '`')
            + f' -- its login field is `{field}`; make_test_login `as` {env}'
        )
    if has('bin', 'rails') or has('config', 'application.rb'):
        return '`bin/rails db:seed` when `db/seeds.rb` makes a user'
    if has('artisan'):
        return '`php artisan db:seed` when a seeder makes a user'
    if has('prisma', 'seed.ts') or has('prisma', 'seed.js'):
        return '`npx prisma db seed` when the seed makes a user'
    return ''


def facts_block(root: str, *, where: str = '') -> str:
    """What the first prompt says about making the test login. `where`: the compose service the
    code runs in (`compose_app`), so its account command runs there too."""
    readme, own, std = readme_lines(root), project_commands(root), standard(root)
    lines = [
        '## Test login',
        'ONLY IF the app keeps its main pages behind a sign-in. Judge that from the running app '
        '(its first page redirects to a login, its API answers 401/403) and its code -- not '
        'from this list: a command below that exists is no sign the app needs one. An app with '
        'no accounts, or whose pages are public (a site, a public API, docs, a CLI, a '
        'library), needs no login: skip this section and end with the ordinary check.',
        'When it does, an app behind a sign-in is proven by signing in. Call `make_test_login` '
        'first, then create that account with the FIRST of these that exists, and do every '
        'step the README adds after it (assigning a team, verifying an email):',
    ]
    n = 1
    if readme:
        lines.append(f'{n}. The README says: ' + '; '.join(f'`{c}`' for c in readme))
        n += 1
    if own:
        lines.append(
            f"{n}. The project's own command (read it first for what it takes): "
            + '; '.join(f'`{c}`' for c in own)
        )
        n += 1
    if std:
        lines.append(f"{n}. The framework's own: {std}.")
        n += 1
    lines.append(
        f"{n}. None of these: the app's own sign-up. Put its URL in the `login_ok` check as "
        '`signup_url` and Varic signs the test login up there; never write an account into the '
        'database by hand.'
    )
    if where:
        lines.append(
            f'The code runs in the compose service `{where}`, so its account command does too: '
            f'`docker compose exec {where} ...`.'
        )
    lines.append(
        'Then end with `login_ok`. An app that serves a sign-in FORM: `login_url` is that page. '
        'A JavaScript frontend over an API (the form is not in the HTML): `api_login_url` is '
        "the backend's sign-in endpoint (find it in its routes), `then_url` an API route or page "
        'only a signed-in person gets, `app_url` the frontend when it is a different URL. '
        'Varic signs in with the test login itself; you never handle the password.'
    )
    return '\n'.join(lines)
