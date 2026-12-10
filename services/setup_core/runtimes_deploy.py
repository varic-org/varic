"""How the repository is deployed, read from its own deploy files as DATA (R745).

A runtime pin goes stale (a `runtime.txt` nobody touched in two years) while the Dockerfile
that ships to production does not, because production breaks the day it does. So setup also
reads what builds and runs the project in production -- Dockerfiles, compose files, CI
workflows, Procfile/Aptfile/app.json/heroku.yml, buildspec, .gitlab-ci, CircleCI -- and pulls
out, per language, the version they run, the system packages they install, what they download
or build, and the CPU architecture they pin.

Nothing is executed, nothing is fetched, an include is never followed (an `extends:` or a
remote `include:` is just text here), and every file goes through `runtimes_files.read`: a
regular file, no symlink, at most 256 KB. At most `MAX_FILES` files are read.

What a file is FOR comes from its path and workflow name (`role`): `production` (prod,
production, deploy, release, live, heroku), `staging` (staging, stage, uat, preprod), `ci`
(test, ci, lint, check, e2e), `dev` (dev, development, local) and `default` for a deploy file
that names none of them (a root `Dockerfile`, `Procfile`, `Aptfile`, `buildspec.yml`). An
unqualified compose file is `dev` (it is how people run it locally) and an unqualified workflow
is `ci`. The policy over these is `runtimes_deploy_policy`'s.

Stdlib leaf for `runtimes_deploy_policy`.
"""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass, field

from setup_core import runtimes_files as files

MAX_FILES = 60
#: Folders a project keeps its Dockerfiles in, walked this deep (cookiecutter-django's
#: `compose/production/django/Dockerfile` is three down).
DOCKER_DIRS = ('dockerfiles', 'compose', 'docker', '.docker', 'deploy', 'deployment', 'ops')
DOCKER_DEPTH = 4

ROLES = ('production', 'default', 'staging', 'ci', 'dev')
_ROLE_WORDS = (
    ('staging', {'staging', 'stage', 'stg', 'uat', 'preprod', 'qa'}),
    ('production', {'prod', 'production', 'deploy', 'deployment', 'release', 'live', 'heroku'}),
    ('ci', {'test', 'tests', 'ci', 'lint', 'check', 'checks', 'e2e', 'pr'}),
    ('dev', {'dev', 'development', 'local', 'devcontainer'}),
)

#: Base image name (its last path segment) -> language.
IMAGE_LANGS = {
    'python': 'python', 'node': 'node', 'golang': 'go', 'go': 'go', 'ruby': 'ruby',
    'rust': 'rust', 'openjdk': 'java', 'eclipse-temurin': 'java', 'amazoncorretto': 'java',
    'zulu-openjdk': 'java', 'sapmachine': 'java', 'maven': 'java', 'gradle': 'java',
}  # fmt: skip
_JAVA_VENDOR = {'amazoncorretto': 'corretto', 'zulu-openjdk': 'zulu'}
_SETUP_ACTIONS = {'python': 'python', 'node': 'node', 'go': 'go', 'java': 'java', 'ruby': 'ruby'}
_BUILDSPEC = {'python': 'python', 'nodejs': 'node', 'golang': 'go', 'java': 'java', 'ruby': 'ruby'}
_PKG = re.compile(r'[a-z0-9][a-z0-9+.\-]{0,80}')
_SEPS = {'&&', '||', ';', '|', '&'}
_AMD = re.compile(r'(?:^|[^a-z0-9])(amd64|x86_64|x86-64|x64)(?:[^a-z0-9]|$)')
_ARM = re.compile(r'(?:^|[^a-z0-9])(arm64|aarch64)(?:[^a-z0-9]|$)')


@dataclass(frozen=True)
class Seen:
    """One language version a deploy file runs."""

    lang: str
    version: str
    source: str
    role: str
    raw: str  # what the file says: `python:3.11-slim-trixie`, `setup-python 3.11`
    vendor: str = ''


@dataclass
class Evidence:
    versions: list = field(default_factory=list)  # [Seen]
    packages: list = field(default_factory=list)  # [(name, source, role)]
    fetched: list = field(default_factory=list)  # [(what, source, role)]
    services: list = field(default_factory=list)  # [(image, source, role)]
    arch: list = field(default_factory=list)  # [(arch, source, why)]
    processes: list = field(default_factory=list)  # [(line, source)]
    compose: list = field(default_factory=list)  # compose files: "docker compose up" works
    files: list = field(default_factory=list)  # what was read

    def __bool__(self) -> bool:
        return bool(self.versions or self.packages or self.fetched or self.arch or self.services)


def role(path: str, name: str = '') -> str:
    words = set(re.split(r'[^a-z0-9]+', f'{path} {name}'.lower()))
    for r, vocab in _ROLE_WORDS:
        if words & vocab:
            return r
    return ''


def shown(text, n: int = 80) -> str:
    """Repository text as it may be put in front of a model: printable, short, no backticks."""
    s = re.sub(r'[^\x20-\x7e]', '?', ' '.join(str(text).split())).replace('`', "'")
    return s[:n] + ('...' if len(s) > n else '')


def _version(tag: str) -> str:
    """The release a tag or value names (`3.11-slim` -> 3.11), '' for a preview or none."""
    m = re.match(r'v?(\d+(?:\.\d+){0,2})([a-z]*)', str(tag or '').strip())
    return m.group(1) if m and m.group(2) not in ('rc', 'a', 'b', 'alpha', 'beta', 'dev') else ''


def image_lang(image: str) -> tuple:
    """`(lang, version, vendor)` of a base image, or ('', '', '') for one that is no runtime."""
    ref = image.split('@', 1)[0]
    name, _, tag = ref.rpartition(':') if ':' in ref.rsplit('/', 1)[-1] else (ref, '', '')
    last = name.rsplit('/', 1)[-1].lower()
    lang = IMAGE_LANGS.get(last, '')
    if not lang:
        return '', '', ''
    if last in ('maven', 'gradle'):
        m = re.search(r'(?:temurin|jdk|openjdk|corretto|zulu)-?(\d+)', tag)
        return ('java', m.group(1), 'temurin') if m else ('', '', '')
    v = _version(tag)
    if not v:
        return '', '', ''
    return lang, v, _JAVA_VENDOR.get(last, 'temurin') if lang == 'java' else ''


def _arch_of(text: str) -> str:
    t = text.lower()
    return 'amd64' if _AMD.search(t) else 'arm64' if _ARM.search(t) else ''


# -- Dockerfiles -----------------------------------------------------------------------------
def _logical(text: str) -> list:
    out, cur = [], ''
    for line in text.splitlines():
        s = line.strip()
        if s.startswith('#') and not cur:
            continue
        if s.endswith('\\'):
            cur += s[:-1] + ' '
            continue
        out.append(cur + s)
        cur = ''
    return [*out, cur] if cur else out


def _subst(word: str, args: dict) -> str:
    def one(m):
        name = m.group(1) or m.group(2)
        return args.get(name.split(':-')[0], name.split(':-')[1] if ':-' in name else '')

    return re.sub(r'\$\{([^}]+)\}|\$([A-Za-z_][A-Za-z0-9_]*)', one, word)


def installs(command: str) -> list:
    """Package names an apt-get/apt/apk/yum/dnf line installs; flags, versions, variables and
    everything after the next shell separator are dropped."""
    words = command.replace(';', ' ; ').replace('&&', ' && ').split()
    out, i = [], 0
    while i < len(words):
        w = words[i]
        verb = words[i + 1] if i + 1 < len(words) else ''
        hit = (w in ('apt-get', 'apt', 'yum', 'dnf', 'microdnf') and verb == 'install') or (
            w == 'apk' and verb == 'add'
        )
        if not hit:
            i += 1
            continue
        i += 2
        while i < len(words) and words[i] not in _SEPS:
            p = words[i]
            i += 1
            if p in ('--virtual', '-t', '-o', '--repository', '-X'):
                i += 1
                continue
            p = re.split(r'[=<>]', p.strip('\'"'), maxsplit=1)[0]
            if not p.startswith('-') and _PKG.fullmatch(p):
                out.append(p)
    return out


def _fetches(command: str) -> list:
    """What a RUN line downloads (`wget`/`curl` of a URL) or builds (`cmake`, `make install`)."""
    out = []
    if re.search(r'\b(wget|curl)\b', command):
        for url in re.findall(r'https?://[^\s\'"|;&)]+', command):
            out.append(url.rstrip('/').rsplit('/', 1)[-1] or url)
    for repo in re.findall(r'git clone\s+(?:--\S+\s+)*\S*?/([\w.-]+?)(?:\.git)?(?:\s|$)', command):
        out.append(f'{repo} (git clone)')
    if re.search(r'\bcmake\b', command):
        out.append('a cmake build')
    return out


def dockerfile(ev: Evidence, rel: str, text: str) -> None:
    r = role(rel) or 'default'
    args, stages = {}, set()
    for line in _logical(text):
        m = re.match(r'(?i)(ARG|ENV)\s+([A-Za-z_][A-Za-z0-9_]*)(?:=|\s+)(\S+)', line)
        if m:
            args.setdefault(m.group(2), m.group(3).strip('\'"'))
            continue
        m = re.match(r'(?i)FROM\s+((?:--\S+\s+)*)(\S+)(?:\s+AS\s+(\S+))?', line)
        if m:
            flags, image = m.group(1), _subst(m.group(2), args)
            if m.group(3):
                stages.add(m.group(3).lower())
            plat = re.search(r'--platform=(\S+)', _subst(flags, args))
            if plat and _arch_of(plat.group(1)):
                ev.arch.append((_arch_of(plat.group(1)), rel, f'--platform={plat.group(1)}'))
            if image.lower() in stages or image == 'scratch':
                continue
            lang, v, vendor = image_lang(image)
            if lang:
                ev.versions.append(Seen(lang, v, rel, r, shown(image, 60), vendor))
            continue
        m = re.match(r'(?i)(RUN|ADD)\s+(.*)', line)
        if not m:
            continue
        body = _subst(m.group(2), args)
        if m.group(1).upper() == 'ADD':
            body = f'wget {body}' if re.search(r'https?://', body) else ''
        ev.packages += [(p, rel, r) for p in installs(body)]
        ev.fetched += [(shown(f, 60), rel, r) for f in _fetches(body)]
        for url in re.findall(r'https?://\S+', body):
            if _arch_of(url.rsplit('/', 1)[-1]):
                ev.arch.append((_arch_of(url.rsplit('/', 1)[-1]), rel, shown(url, 80)))


# -- YAML-ish files (read line by line: no YAML parser in the stdlib, and none is needed) ----
def _value(line: str) -> str:
    v = line.split(':', 1)[1].split(' #', 1)[0].strip().strip('\'"')
    return '' if v.startswith(('[', '{', '$', '>', '|')) else v


def workflow(ev: Evidence, rel: str, text: str) -> None:
    m = re.search(r'^name:\s*(.+)$', text, re.M)
    r = role(rel.rsplit('/', 1)[-1], m.group(1) if m else '') or 'ci'
    for line in text.splitlines():
        s = line.strip().lstrip('- ')
        m = re.match(r'(python|node|go|java|ruby)-version:', s)
        if m:
            v = _version(_value(s))
            if v:
                lang = _SETUP_ACTIONS[m.group(1)]
                ev.versions.append(Seen(lang, v, rel, r, f'setup-{m.group(1)} {v}'))
            continue
        m = re.match(r'uses:\s*dtolnay/rust-toolchain@(\d+\.\d+(?:\.\d+)?)', s)
        if m:
            ev.versions.append(Seen('rust', m.group(1), rel, r, f'rust-toolchain {m.group(1)}'))
            continue
        if re.match(r'(image|container):\s*\S', s):
            _image(ev, rel, r, _value(s))
        elif s.startswith('runs-on:') and _arch_of(s):
            ev.arch.append((_arch_of(s), rel, shown(s, 60)))
        elif re.match(r'platforms?:', s) and _arch_of(s) and ',' not in s:
            ev.arch.append((_arch_of(s), rel, shown(s, 60)))
        if s.startswith('run:'):
            ev.packages += [(p, rel, r) for p in installs(s[4:])]


def _image(ev: Evidence, rel: str, r: str, image: str) -> None:
    if not image or not re.fullmatch(r'[\w.\-/:@${}]+', image):
        return
    lang, v, vendor = image_lang(image)
    if lang:
        ev.versions.append(Seen(lang, v, rel, r, shown(image, 60), vendor))
    elif '$' not in image:
        ev.services.append((shown(image, 60), rel, r))


def images_only(ev: Evidence, rel: str, text: str, default_role: str) -> None:
    """compose, .gitlab-ci.yml, CircleCI: their `image:` lines and pinned platforms."""
    r = role(rel) or default_role
    for line in text.splitlines():
        s = line.strip().lstrip('- ')
        if s.startswith('image:'):
            _image(ev, rel, r, _value(s))
        elif s.startswith('platform:') and _arch_of(s):
            ev.arch.append((_arch_of(s), rel, shown(s, 60)))


def buildspec(ev: Evidence, rel: str, text: str) -> None:
    r = role(rel) or 'default'
    inside, indent = False, 0
    for line in text.splitlines():
        if not line.strip() or line.strip().startswith('#'):
            continue
        lead = len(line) - len(line.lstrip())
        if line.strip().startswith('runtime-versions:'):
            inside, indent = True, lead
            continue
        if inside and lead <= indent:
            inside = False
        m = re.match(r'\s+(python|nodejs|golang|java|ruby):\s*[\'"]?([\w.]+)', line)
        if inside and m:
            v = _version(re.sub(r'^[a-z]+', '', m.group(2)))
            if v:
                ev.versions.append(Seen(_BUILDSPEC[m.group(1)], v, rel, r, shown(line, 40)))
        elif not inside:
            ev.packages += [(p, rel, r) for p in installs(line)]


def heroku(ev: Evidence, root: str) -> None:
    text = files.read(root, 'Procfile')
    if text:
        ev.files.append('Procfile')
        for line in text.splitlines():
            if re.match(r'[\w-]+:\s*\S', line):
                ev.processes.append((shown(line, 100), 'Procfile'))
    text = files.read(root, 'Aptfile')
    if text:
        ev.files.append('Aptfile')
        for line in text.splitlines():
            s = line.split('#', 1)[0].strip()
            if s.startswith(('http://', 'https://')):
                ev.fetched.append((shown(s.rsplit('/', 1)[-1], 60), 'Aptfile', 'default'))
            elif s and _PKG.fullmatch(s):
                ev.packages.append((s, 'Aptfile', 'default'))
    text = files.read(root, 'app.json')
    if text:
        ev.files.append('app.json')
        for url in re.findall(r'"url"\s*:\s*"([^"]+)"', text)[:10]:
            ev.fetched.append((f'buildpack {shown(url, 60)}', 'app.json', 'default'))


def _is_dir(root: str, rel: str) -> bool:
    try:
        return stat.S_ISDIR(os.lstat(os.path.join(root, rel)).st_mode)
    except OSError:
        return False


def _listing(root: str, rel: str) -> list:
    try:
        return sorted(os.listdir(os.path.join(root, rel) if rel else root))
    except OSError:
        return []


def _dockerfiles(root: str) -> list:
    found = []
    for d in files.dirs(root):
        found += [f'{d}/{n}' if d else n for n in _listing(root, d) if _docker_name(n)]
    level = [d for d in DOCKER_DIRS if _is_dir(root, d)]
    for _ in range(DOCKER_DEPTH):
        nxt = []
        for d in level:
            for n in _listing(root, d):
                sub = f'{d}/{n}'
                if _docker_name(n):
                    found.append(sub)
                elif n not in files.SKIP_DIRS and _is_dir(root, sub):
                    nxt.append(sub)
        level = nxt
    return list(dict.fromkeys(found))


def _docker_name(n: str) -> bool:
    low = n.lower()
    return low.startswith('dockerfile') or low.endswith('.dockerfile')


def gather(root: str) -> Evidence:
    """Everything the deploy files say, in a fixed order: Dockerfiles, compose, workflows,
    the other CIs, Heroku. Reads at most MAX_FILES files."""
    ev = Evidence()
    jobs = [(p, dockerfile) for p in _dockerfiles(root)]
    for n in _listing(root, ''):
        if re.fullmatch(r'(docker-)?compose[\w.-]*\.ya?ml', n):
            ev.compose.append(n)
            jobs.append((n, lambda e, p, t: images_only(e, p, t, 'dev')))
        elif re.fullmatch(r'buildspec[\w.-]*\.ya?ml', n):
            jobs.append((n, buildspec))
    for n in _listing(root, '.github/workflows'):
        if n.endswith(('.yml', '.yaml')):
            jobs.append((f'.github/workflows/{n}', workflow))
    jobs.append(('.gitlab-ci.yml', lambda e, p, t: images_only(e, p, t, 'ci')))
    jobs.append(('.circleci/config.yml', lambda e, p, t: images_only(e, p, t, 'ci')))
    for rel, parse in jobs[:MAX_FILES]:
        text = files.read(root, rel)
        if text is None:
            continue
        ev.files.append(rel)
        parse(ev, rel, text)
    heroku(ev, root)
    return ev
