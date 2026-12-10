"""The files a repository names its language runtimes in, read as DATA (`runtimes.detect`).

Nothing here executes a repository file, and nothing is handed to a tool that would: a
`.mise.toml` is opened by Varic and only its `[tools]` strings are read -- its `[env]`,
`[hooks]` and `[tasks]` are repository-controlled code and never leave this module. A file is
read only when it is a regular file (`lstat`: a symlink is never followed, in or out of the
root) and at most 256 KB.

TOML: `tomllib` when the interpreter has it (3.11+; host_agent allows 3.10), else a restricted
line reader that extracts `[section]` `key = "string"` and `key = ["a", "b"]` and nothing else.

Stdlib leaf for `runtimes`.
"""

from __future__ import annotations

import json
import os
import re
import stat

try:
    import tomllib
except ImportError:  # Python 3.10
    tomllib = None

MAX_BYTES = 256 * 1024
#: How deep under the root a monorepo's version files are looked for.
MAX_DEPTH = 2
#: Folders never looked in: what a package manager filled, build output, VCS.
SKIP_DIRS = frozenset(
    {
        'node_modules', '.venv', 'venv', 'vendor', 'site-packages', '.tox', '__pypackages__',
        'target', 'build', 'dist', '.next', '__pycache__', '.gradle', '.m2', '.git',
    }
)  # fmt: skip


def read(root: str, rel: str) -> str | None:
    """`root/rel` as text when it is a regular file of at most MAX_BYTES, else None."""
    path = os.path.join(root, rel)
    try:
        st = os.lstat(path)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_BYTES:
        return None
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    except OSError:
        return None
    with os.fdopen(fd, 'rb') as fh:
        return fh.read(MAX_BYTES + 1).decode('utf-8', errors='replace')


def is_file(root: str, rel: str) -> bool:
    try:
        return stat.S_ISREG(os.lstat(os.path.join(root, rel)).st_mode)
    except OSError:
        return False


def dirs(root: str) -> list:
    """Repo-relative folders to look in: the root, then depth 1, then depth 2, each level in
    name order -- the order precedence follows. Symlinked folders are not entered."""
    out, level = [''], ['']
    for _ in range(MAX_DEPTH):
        nxt = []
        for rel in level:
            try:
                names = sorted(os.listdir(os.path.join(root, rel) if rel else root))
            except OSError:
                continue
            for name in names:
                if name in SKIP_DIRS or name.startswith('.'):
                    continue
                sub = f'{rel}/{name}' if rel else name
                try:
                    if stat.S_ISDIR(os.lstat(os.path.join(root, sub)).st_mode):
                        nxt.append(sub)
                except OSError:
                    continue
        out += nxt
        level = nxt
    return out


# -- TOML ----------------------------------------------------------------------------------
_SECTION = re.compile(r'^\[\s*([^\[\]]+?)\s*\]\s*(?:#.*)?$')
_KEY = r'(?:[A-Za-z0-9_:-]+|"[^"]*"|\'[^\']*\')'
_STRING = r'(?:"((?:[^"\\]|\\.)*)"|\'([^\']*)\')'
_PAIR = re.compile(rf'^({_KEY})\s*=\s*{_STRING}\s*(?:#.*)?$')
_LIST = re.compile(rf'^({_KEY})\s*=\s*\[([^\]]*)\]\s*(?:#.*)?$')


def _unquote(k: str) -> str:
    return k[1:-1] if k[:1] in '"\'' else k


def _split_section(name: str) -> list:
    return [_unquote(p.strip()) for p in re.findall(r'"[^"]*"|\'[^\']*\'|[^.]+', name)]


def toml_lines(text: str) -> dict:
    """The restricted reader: `[a.b]` sections, string and one-line string-list values."""
    out: dict = {}
    here = out
    for raw in (text or '').splitlines():
        line = raw.strip()
        m = _SECTION.match(line)
        if m and not line.startswith('[['):
            here = out
            for part in _split_section(m.group(1)):
                if not isinstance(here.get(part), dict):
                    here[part] = {}
                here = here[part]
            continue
        m = _PAIR.match(line)
        if m:
            here[_unquote(m.group(1))] = m.group(2) if m.group(2) is not None else m.group(3)
            continue
        m = _LIST.match(line)
        if m:
            items = re.findall(_STRING, m.group(2))
            here[_unquote(m.group(1))] = [a if a else b for a, b in items]
    return out


def toml(text: str) -> dict:
    if tomllib is not None:
        try:
            return tomllib.loads(text or '')
        except (tomllib.TOMLDecodeError, ValueError):
            return {}
    return toml_lines(text)


def dig(data, *path):
    for p in path:
        data = data.get(p) if isinstance(data, dict) else None
    return data


# -- per-language files --------------------------------------------------------------------
# Each returns `(raw, how, vendor, extras)` rows in the order of the table in the plan
# (precedence): `how` is 'version' (exact, prefix or a channel), 'range', 'present' or 'unsupported'.


def first_line(text: str | None) -> str | None:
    if text is None:
        return None
    for line in text.splitlines():
        line = line.split('#', 1)[0].strip()
        if line:
            return line
    return ''


def tool_versions(text: str | None, name: str) -> str | None:
    # asdf writes `nodejs`/`golang`; mise reads `node`/`go` in the same file too.
    names = {'nodejs': ('nodejs', 'node'), 'golang': ('golang', 'go')}.get(name, (name,))
    for line in (text or '').splitlines():
        words = line.split('#', 1)[0].split()
        if len(words) >= 2 and words[0] in names:
            return words[1]
    return None


def mise_tool(text: str | None, lang: str) -> str | None:
    """`[tools] <lang> = "<v>"` (or `core:<lang>`), a static string only: a list's first
    string, never a template (`{{ ... }}`) and never an inline table's code."""
    tools = dig(toml(text), 'tools') if text is not None else None
    if not isinstance(tools, dict):
        return None
    names = {'node': ('node', 'nodejs'), 'go': ('go', 'golang')}.get(lang, (lang,))
    for n in names:
        for k in (n, f'core:{n}'):
            v = tools.get(k)
            v = v[0] if isinstance(v, list) and v else v
            if isinstance(v, str) and '{{' not in v and '{%' not in v:
                return v
    return None


def _volta(pkg: dict) -> str | None:
    v = dig(pkg, 'volta', 'node')
    return v if isinstance(v, str) else None


def _dev_engines(pkg: dict) -> str | None:
    rt = dig(pkg, 'devEngines', 'runtime')
    for item in rt if isinstance(rt, list) else [rt]:
        if isinstance(item, dict) and item.get('name') == 'node':
            v = item.get('version')
            return v if isinstance(v, str) else None
    return None


def _package(text: str | None) -> dict:
    try:
        data = json.loads(text) if text else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def python(root: str, d: str) -> list:
    j = lambda n: f'{d}/{n}' if d else n  # noqa: E731
    rows = []
    rows.append((j('.python-version'), first_line(read(root, j('.python-version'))), 'version'))
    rt = read(root, j('runtime.txt'))
    if rt is not None:
        line = (first_line(rt) or '').lower()
        m = re.fullmatch(r'python-(\S+)', line)
        rows.append((j('runtime.txt'), m.group(1) if m else line, 'version'))
    rows.append(
        (j('.tool-versions'), tool_versions(read(root, j('.tool-versions')), 'python'), 'version')
    )
    pipfile = read(root, j('Pipfile'))
    if pipfile is not None:
        req = dig(toml(pipfile), 'requires') or {}
        full, short = req.get('python_full_version'), req.get('python_version')
        rows.append(
            (
                j('Pipfile'),
                full if isinstance(full, str) else short if isinstance(short, str) else None,
                'version',
            )
        )
    pp = read(root, j('pyproject.toml'))
    if pp is not None:
        data = toml(pp)
        for value in (
            dig(data, 'project', 'requires-python'),
            dig(data, 'tool', 'poetry', 'dependencies', 'python'),
        ):
            rows.append((j('pyproject.toml'), value if isinstance(value, str) else None, 'range'))
    m = re.search(r'python_requires\s*=\s*[\'"]([^\'"]+)', read(root, j('setup.py')) or '')
    rows.append((j('setup.py'), m.group(1) if m else None, 'range'))
    m = re.search(r'^\s*python_requires\s*=\s*(\S[^\n#;]*)', read(root, j('setup.cfg')) or '', re.M)
    rows.append((j('setup.cfg'), m.group(1).strip() if m else None, 'range'))
    for name in ('mise.toml', '.mise.toml'):
        rows.append((j(name), mise_tool(read(root, j(name)), 'python'), 'version'))
    present = ('manage.py', 'Pipfile', 'pyproject.toml', 'setup.py', 'uv.lock', 'poetry.lock')
    names = _listing(root, d)
    reqs = sorted(n for n in names if re.fullmatch(r'requirements.*\.txt', n))
    for name in [*reqs, *present]:
        if is_file(root, j(name)):
            rows.append((j(name), None, 'present'))
    return rows


def node(root: str, d: str) -> list:
    j = lambda n: f'{d}/{n}' if d else n  # noqa: E731
    rows = []
    for name in ('.nvmrc', '.node-version'):
        rows.append((j(name), first_line(read(root, j(name))), 'version'))
    rows.append(
        (j('.tool-versions'), tool_versions(read(root, j('.tool-versions')), 'nodejs'), 'version')
    )
    raw = read(root, j('package.json'))
    pkg = _package(raw)
    rows.append((j('package.json'), _volta(pkg), 'version'))
    rows.append((j('package.json'), _dev_engines(pkg), 'range'))
    engines = dig(pkg, 'engines', 'node')
    rows.append((j('package.json'), engines if isinstance(engines, str) else None, 'range'))
    for name in ('mise.toml', '.mise.toml'):
        rows.append((j(name), mise_tool(read(root, j(name)), 'node'), 'version'))
    if raw is not None:
        rows.append((j('package.json'), None, 'present'))
    return rows


def go(root: str, d: str) -> list:
    j = lambda n: f'{d}/{n}' if d else n  # noqa: E731
    rows = []
    mod = read(root, j('go.mod'))
    if mod is not None:
        m = re.search(r'^\s*toolchain\s+go(\S+)', mod, re.M)
        rows.append((j('go.mod'), m.group(1) if m else None, 'version'))
        m = re.search(r'^\s*go\s+(\d+\.\d+(?:\.\d+)?)\s*$', mod, re.M)
        rows.append((j('go.mod'), m.group(1) if m else None, 'version'))
    rows.append((j('.go-version'), first_line(read(root, j('.go-version'))), 'version'))
    rows.append(
        (j('.tool-versions'), tool_versions(read(root, j('.tool-versions')), 'golang'), 'version')
    )
    for name in ('mise.toml', '.mise.toml'):
        rows.append((j(name), mise_tool(read(root, j(name)), 'go'), 'version'))
    if mod is not None:
        rows.append((j('go.mod'), None, 'present'))
    return rows


_SDKMAN = {'tem': 'temurin', 'zulu': 'zulu', 'amzn': 'corretto'}


def _java_major(v: str | None) -> str | None:
    """`1.8` and `VERSION_1_8` are Java 8."""
    if not v:
        return None
    v = v.replace('_', '.')
    m = re.fullmatch(r'1\.(\d+)', v)
    return m.group(1) if m else v


def _pom_java(text: str) -> str | None:
    props = dict(re.findall(r'<([\w.-]+)>\s*([^<\s]+)\s*</\1>', dig_xml(text, 'properties')))
    plugin = re.search(
        r'<artifactId>\s*maven-compiler-plugin\s*</artifactId>(.*?)</plugin>', text, re.S
    )
    found = [props.get('maven.compiler.release')]
    if plugin:
        m = re.search(r'<release>\s*([^<\s]+)\s*</release>', plugin.group(1))
        found.append(m.group(1) if m else None)
    found += [props.get('maven.compiler.source'), props.get('java.version')]
    for v in found:
        if v and v.startswith('${') and v.endswith('}'):
            v = props.get(v[2:-1])
        if v and not v.startswith('${'):
            return _java_major(v)
    return None


def dig_xml(text: str, tag: str) -> str:
    m = re.search(rf'<{tag}>(.*?)</{tag}>', text or '', re.S)
    return m.group(1) if m else ''


def _gradle_java(text: str) -> str | None:
    for pattern in (
        r'JavaLanguageVersion\.of\(\s*(\d+)\s*\)',
        r'jvmToolchain\(\s*(\d+)\s*\)',
        r'sourceCompatibility\s*=\s*[\'"]?(?:JavaVersion\.VERSION_)?(\d+(?:[._]\d+)?)',
    ):
        m = re.search(pattern, text)
        if m:
            return _java_major(m.group(1))
    return None


def java(root: str, d: str) -> list:
    j = lambda n: f'{d}/{n}' if d else n  # noqa: E731
    rows = []
    rows.append((j('.java-version'), first_line(read(root, j('.java-version'))), 'version'))
    m = re.search(r'^\s*java\s*=\s*(\S+)', read(root, j('.sdkmanrc')) or '', re.M)
    if m:
        number, _, dist = m.group(1).partition('-')
        vendor = _SDKMAN.get(dist, 'temurin')
        note = (
            ''
            if dist in _SDKMAN or not dist
            else f'`{j(".sdkmanrc")}` asks for the `{dist}` build; Varic installs Temurin'
        )
        rows.append((j('.sdkmanrc'), f'{vendor}-{number}', 'version', note))
    rows.append(
        (j('.tool-versions'), tool_versions(read(root, j('.tool-versions')), 'java'), 'version')
    )
    pom = read(root, j('pom.xml'))
    if pom is not None:
        rows.append((j('pom.xml'), _pom_java(pom), 'major'))
    gradle = [n for n in ('build.gradle', 'build.gradle.kts') if is_file(root, j(n))]
    for name in gradle:
        rows.append((j(name), _gradle_java(read(root, j(name)) or ''), 'major'))
    for name in ('mise.toml', '.mise.toml'):
        rows.append((j(name), mise_tool(read(root, j(name)), 'java'), 'version'))
    for name in ['pom.xml'] * (pom is not None) + gradle:
        rows.append((j(name), None, 'present'))
    return rows


def java_extras(root: str, d: str) -> tuple:
    """Maven or Gradle, when the project has no wrapper of its own to fetch it."""
    j = lambda n: f'{d}/{n}' if d else n  # noqa: E731
    out = []
    if is_file(root, j('pom.xml')) and not is_file(root, j('mvnw')):
        out.append('tool:maven')
    if any(is_file(root, j(n)) for n in ('build.gradle', 'build.gradle.kts')) and not is_file(
        root, j('gradlew')
    ):
        out.append('tool:gradle')
    return tuple(out)


def rust(root: str, d: str) -> list:
    j = lambda n: f'{d}/{n}' if d else n  # noqa: E731
    rows = []
    for name in ('rust-toolchain.toml', 'rust-toolchain'):
        text = read(root, j(name))
        if text is None:
            continue
        if name.endswith('.toml') or '[toolchain]' in text:
            tc = dig(toml(text), 'toolchain') or {}
            extras = tuple(
                f'component:{c}' for c in tc.get('components') or () if isinstance(c, str)
            )
            extras += tuple(f'target:{t}' for t in tc.get('targets') or () if isinstance(t, str))
            channel = tc.get('channel')
            rows.append(
                (j(name), channel if isinstance(channel, str) else None, 'version', '', extras)
            )
        else:
            rows.append((j(name), first_line(text), 'version'))
    cargo = read(root, j('Cargo.toml'))
    if cargo is not None:
        data = toml(cargo)
        mv = dig(data, 'package', 'rust-version') or dig(
            data, 'workspace', 'package', 'rust-version'
        )
        rows.append((j('Cargo.toml'), f'>={mv}' if isinstance(mv, str) and mv else None, 'range'))
    rows.append(
        (j('.tool-versions'), tool_versions(read(root, j('.tool-versions')), 'rust'), 'version')
    )
    for name in ('mise.toml', '.mise.toml'):
        rows.append((j(name), mise_tool(read(root, j(name)), 'rust'), 'version'))
    if cargo is not None:
        rows.append((j('Cargo.toml'), None, 'present'))
    return rows


def ruby(root: str, d: str) -> list:
    j = lambda n: f'{d}/{n}' if d else n  # noqa: E731
    rows = []
    rows.append((j('.ruby-version'), first_line(read(root, j('.ruby-version'))), 'version'))
    rows.append(
        (j('.tool-versions'), tool_versions(read(root, j('.tool-versions')), 'ruby'), 'version')
    )
    gemfile = read(root, j('Gemfile'))
    if gemfile is not None:
        m = re.search(r'^\s*ruby\s+[\'"]([^\'"]+)[\'"]', gemfile, re.M)
        follow = re.search(r'^\s*ruby\s+file:\s*[\'"]([^\'"]+)[\'"]', gemfile, re.M)
        if m:
            value = m.group(1).strip()
            rows.append(
                (j('Gemfile'), value, 'range' if re.match(r'[~<>=!]', value) else 'version')
            )
        elif follow:
            target = os.path.normpath(os.path.join(d, follow.group(1))).replace(os.sep, '/')
            inside = not target.startswith('..') and not os.path.isabs(target)
            rows.append(
                (j('Gemfile'), first_line(read(root, target)) if inside else None, 'version')
            )
    m = re.search(r'RUBY VERSION\s*\n\s+ruby (\S+)', read(root, j('Gemfile.lock')) or '')
    rows.append((j('Gemfile.lock'), m.group(1) if m else None, 'version'))
    for name in ('mise.toml', '.mise.toml'):
        rows.append((j(name), mise_tool(read(root, j(name)), 'ruby'), 'version'))
    if gemfile is not None:
        rows.append((j('Gemfile'), None, 'present'))
    return rows


def _listing(root: str, d: str) -> list:
    try:
        return os.listdir(os.path.join(root, d) if d else root)
    except OSError:
        return []


PARSERS = {'python': python, 'node': node, 'go': go, 'java': java, 'rust': rust, 'ruby': ruby}
