"""A private package or image registry's login: which files hold it, when a project needs it, and
how a failed install says so (R439).

The laptop sandbox hides `~/.npmrc`, `~/.pypirc`, `~/.docker/config.json` and the rest
(`sandbox.SECRETS`), so a private package fails. Setup may ask ONCE per run per tool to read
them -- a secret-class card, asked in Auto too -- and a yes lets later commands READ exactly
that tool's files, never write them (`sandbox.profile(logins=...)`).

Stdlib leaf, shared: both planes read an install failure the same way. A box has no such files,
so there the answer is always "needs your private registry login".
"""

from __future__ import annotations

import json
import os
import re

PREFIX = 'registry-login:'
#: Under HOME, what holds each tool's login. Read-only even when granted.
FILES = {
    'npm': ('.npmrc', '.yarnrc', '.yarnrc.yml'),
    'pip': ('.pypirc', '.config/pip/pip.conf', 'Library/Application Support/pip/pip.conf'),
    'docker': ('.docker/config.json',),
}
_PROGRAMS = {
    'npm': 'npm',
    'npx': 'npm',
    'yarn': 'npm',
    'pnpm': 'npm',
    'bun': 'npm',
    'corepack': 'npm',
    'pip': 'pip',
    'pip3': 'pip',
    'uv': 'pip',
    'poetry': 'pip',
    'pipenv': 'pip',
    'pdm': 'pip',
    'docker': 'docker',
    'docker-compose': 'docker',
}
_INSTALLS = {
    'npm': {'install', 'i', 'ci', 'add', 'update', 'exec', 'x'},
    'npx': None,
    'yarn': {None, 'install', 'add', 'dlx'},
    'pnpm': {'install', 'i', 'add', 'dlx', 'update'},
    'bun': {'install', 'i', 'add', 'x'},
    'pip': {'install', 'download'},
    'pip3': {'install', 'download'},
    'uv': {'pip', 'sync', 'add', 'run'},
    'poetry': {'install', 'add', 'update'},
    'pipenv': {'install', 'sync'},
    'pdm': {'install', 'sync', 'add'},
    'docker': {'pull', 'run', 'build', 'compose', 'create'},
    'docker-compose': {'up', 'pull', 'build', 'run', 'create'},
}
_COMPOSE_INSTALLS = {'up', 'pull', 'build', 'run', 'create'}

_NPM_STRONG = re.compile(
    r'\bE40[13]\b|\bENEEDAUTH\b|ERR_PNPM_FETCH_40[13]|\bYN00(?:41|33)\b'
    r'|\b40[13] (?:Unauthorized|Forbidden) - (?:GET|PUT) https?://'
    r'|Request failed \\?"40[13] |Unable to authenticate, need:',
    re.I,
)
_NPM_WEAK = re.compile(
    r'(?:404 Not Found - GET|ERR_PNPM_FETCH_404\s+GET) https?://\S*/@[\w.-]+%2f'
    r'|\bYN0035\b.*@[\w.-]+/',
    re.I,
)
_PIP_STRONG = re.compile(
    r'\b40[13] Client Error|HTTP error 40[13]|status client error \(40[13]|\bUser for [\w.-]+:',
    re.I,
)
_PIP_WEAK = re.compile(
    r'No matching distribution found|Could not find a version that satisfies', re.I
)
#: The lines where pip and uv name the index they asked.
_PIP_INDEX_LINE = re.compile(
    r'Looking in indexes:|for url|Failed to fetch|while getting|Client Error', re.I
)
_DOCKER_STRONG = re.compile(
    r'unauthorized: authentication required|no basic auth credentials|failed to authorize'
    r'|failed to fetch (?:anonymous|oauth) token|error from registry: (?:denied|unauthorized)'
    r'|manifests/\S+": (?:unauthorized|denied)',
    re.I,
)
#: A missing repository says this too, so it is not proof of a login.
_DOCKER_WEAK = re.compile(
    r'pull access denied|denied: requested access to the resource is denied', re.I
)
_PUBLIC_NPM = ('registry.npmjs.org', 'registry.yarnpkg.com')
_PUBLIC_PIP = ('pypi.org', 'files.pythonhosted.org', 'pypi.python.org')
#: Registries whose images are mostly public: an image there is not asked about up front
#: (a failed pull from one still is).
_PUBLIC_IMAGES = (
    'docker.io',
    'index.docker.io',
    'registry-1.docker.io',
    'ghcr.io',
    'quay.io',
    'gcr.io',
    'mcr.microsoft.com',
    'public.ecr.aws',
    'registry.k8s.io',
    'docker.elastic.co',
    'lscr.io',
    'cgr.dev',
)
_URL_HOST = re.compile(r'https?://([^/\s:\'"]+)')
_LABEL = {'npm': 'npm', 'pip': 'pip', 'docker': 'Docker'}
_WHAT = {'npm': 'package', 'pip': 'package', 'docker': 'image'}


def key(tool: str) -> str:
    return PREFIX + tool


def tool_of_key(k: str) -> str:
    return k[len(PREFIX) :] if str(k).startswith(PREFIX) else ''


def _program(argv: list) -> tuple[str, list]:
    """The package tool an argv runs, past `env`/`python -m pip`, and its arguments."""
    tokens = [str(a) for a in argv or []]
    while tokens and (os.path.basename(tokens[0]) == 'env' or '=' in tokens[0]):
        tokens = tokens[1:]
    if not tokens:
        return '', []
    program = os.path.basename(tokens[0])
    if program.startswith('python') and tokens[1:3] == ['-m', 'pip']:
        return 'pip', tokens[3:]
    return program, tokens[1:]


def tool_of(argv) -> str:
    return _PROGRAMS.get(_program(argv)[0], '')


def is_install(argv) -> bool:
    """A command that fetches packages or images: where a login is first needed."""
    program, args = _program(argv)
    subs = _INSTALLS.get(program, set())
    if subs is None:
        return True
    words = [a for a in args if not a.startswith('-')]
    sub = words[0] if words else None
    if program == 'docker' and sub == 'compose':
        return any(w in _COMPOSE_INSTALLS for w in words[1:])
    return sub in subs


def _host(url: str) -> str:
    m = _URL_HOST.search(url)
    return m.group(1).lower() if m else ''


def _private(url: str, public: tuple) -> str:
    """The URL's host when it is not one of `public`, else ''."""
    host = _host(url)
    return host if host and not any(host == p or host.endswith('.' + p) for p in public) else ''


def failure(argv, output: str) -> dict | None:
    """`{tool, strong, evidence}` when an install failed for want of a registry login, or None.
    `strong`: an actual auth refusal, so the card recommends Allow."""
    output = output or ''
    tool = tool_of(argv)
    for t, strong, weak in (
        ('npm', _NPM_STRONG, _NPM_WEAK),
        ('pip', _PIP_STRONG, _PIP_WEAK),
        ('docker', _DOCKER_STRONG, _DOCKER_WEAK),
    ):
        if tool and tool != t:
            continue
        for pattern, is_strong in ((strong, True), (weak, False)):
            m = pattern.search(output)
            if not m or (t == 'pip' and not _pip_private(argv, output)):
                continue
            line = next((ln for ln in output.splitlines() if m.group(0) in ln), m.group(0))
            return {'tool': t, 'strong': is_strong, 'evidence': line.strip()[:200]}
    return None


def _pip_private(argv, output: str) -> bool:
    """pip's failures name a private registry only when an index other than PyPI is in play."""
    _p, args = _program(argv)
    urls = [
        u
        for line in output.splitlines()
        if _PIP_INDEX_LINE.search(line)
        for u in re.findall(r'https?://[^\s`,()"\']+', line)
    ]
    for i, a in enumerate(args):
        name, eq, value = a.partition('=')
        if name in ('-i', '--index-url', '--extra-index-url', '--index'):
            urls.append(value if eq else (args[i + 1] if i + 1 < len(args) else ''))
    return any(_private(u, _PUBLIC_PIP) for u in urls)


def denied_file(output: str) -> str:
    """The tool whose login file the sandbox refused to read (`Operation not permitted`), or ''."""
    for line in (output or '').splitlines():
        if 'Operation not permitted' not in line and 'EPERM' not in line:
            continue
        for tool, files in FILES.items():
            if any(re.search(re.escape('/' + f) + r"(?:$|[\s'\",:)])", line) for f in files):
                return tool
    return ''


def present(home: str, tool: str) -> list:
    """The tool's login files that exist under HOME, as `~/...`. Whether a file exists is not
    its contents: varic never opens them."""
    return [f'~/{f}' for f in FILES.get(tool, ()) if home and os.path.isfile(os.path.join(home, f))]


def _read(path: str) -> str:
    try:
        with open(path, encoding='utf-8', errors='replace') as fh:
            return fh.read(200_000)
    except OSError:
        return ''


def _npm_config(root: str) -> str:
    for name in ('.npmrc', '.yarnrc', '.yarnrc.yml'):
        text = _read(os.path.join(root, name))
        for line in text.splitlines():
            line = line.strip()
            if line.startswith(('#', ';')):
                continue
            url = _private(line, _PUBLIC_NPM)
            if re.search(r'registry|npmRegistryServer|npmScopes', line, re.I) and url:
                return f"the project's {name} names a private registry ({url})"
            if re.search(r'_authToken|_auth\b|always-auth|npmAuthToken|npmAlwaysAuth', line):
                return f"the project's {name} expects a registry login"
    try:
        package = json.loads(_read(os.path.join(root, 'package.json')) or '{}')
    except ValueError:
        package = {}
    registry = (
        (package.get('publishConfig') or {}).get('registry', '')
        if isinstance(package, dict)
        else ''
    )
    host = _private(str(registry), _PUBLIC_NPM)
    return f"package.json's publishConfig names a private registry ({host})" if host else ''


def _pip_config(root: str) -> str:
    names = ['requirements.txt', 'pyproject.toml', 'Pipfile']
    names += [f for f in os.listdir(root) if re.match(r'requirements[\w.-]*\.(?:txt|in)$', f)]
    req = os.path.join(root, 'requirements')
    if os.path.isdir(req):
        names += [os.path.join('requirements', f) for f in os.listdir(req) if f.endswith('.txt')]
    for name in dict.fromkeys(names):
        for line in _read(os.path.join(root, name)).splitlines():
            if line.lstrip().startswith('#'):
                continue
            if not re.search(r'index-url|--index\b|^\s*-i\s|^\s*url\s*=|\bindex\b', line):
                continue
            host = _private(line, _PUBLIC_PIP)
            if host:
                return f'{name} installs from a private index ({host})'
    return ''


_IMAGE = re.compile(r'^\s*image:\s*["\']?([^\s"\'#]+)', re.M)


def _docker_config(root: str) -> str:
    for name in ('compose.yaml', 'compose.yml', 'docker-compose.yml', 'docker-compose.yaml'):
        for image in _IMAGE.findall(_read(os.path.join(root, name))):
            first = image.split('/', 1)[0]
            if '/' not in image or '$' in image or not re.search(r'[.:]', first):
                continue
            host = first.split(':', 1)[0].lower()
            if host in ('localhost', '127.0.0.1') or not _private(
                f'https://{host}', _PUBLIC_IMAGES
            ):
                continue
            return f'{name} pulls {image} from a private registry ({host})'
    return ''


def project_needs(root: str) -> dict:
    """`{tool: evidence}` for each tool the project's own files say installs from a private
    registry. Read from the project folder only."""
    if not root or not os.path.isdir(root):
        return {}
    found = {'npm': _npm_config(root), 'pip': _pip_config(root), 'docker': _docker_config(root)}
    return {t: why for t, why in found.items() if why}


def question(tool: str, files: list) -> str:
    """The card: which login, where, for how long."""
    where = ', '.join(f'`{f}`' for f in files) or f'`~/{FILES[tool][0]}`'
    return (
        f'This project needs your private {_WHAT[tool]} login ({where}). '
        'Let setup use it for this run?'
    )


#: What the agent puts in `blocked_by` when there is no login to use.
BLOCKED = 'needs your private registry login'


def refused(tool: str) -> str:
    return (
        f'They did not let setup use their {_LABEL[tool]} registry login. Stop retrying installs '
        f'of the private {_WHAT[tool]} and do not work around it; finish what does not need it '
        f'and put "{BLOCKED}" in blocked_by.'
    )


def allowed(tool: str) -> str:
    return (
        f'They let setup READ their {_LABEL[tool]} registry login for the rest of this run: run '
        'the install again as it was. Never copy, print or change those files.'
    )
