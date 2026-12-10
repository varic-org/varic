"""A command that installs, switches, downloads or builds a language runtime (R743 §4).

Never the setup agent's to run: Varic installs the runtimes the repository declares before the
agent starts (`runtimes`), and an agent that reaches for mise, pyenv or a python.org tarball is
improvising one -- in the cloud incident that started this, ~100 commands of compiling Python
and patching the build script. `classify` makes every match STOP, in the cage and off it, in
Auto and Manual; it is checked before the plane is.

Package managers stay allowed: `corepack`, `uv sync`, `pip install -r`, `npm ci`, `go build`.
Split from `classify_rules.py` at the 500-line wall. Stdlib leaf.
"""

from __future__ import annotations

import os
import re
import shlex

from setup_core.classify_wrap import _program

#: Version managers and runtime installers: any use of them is a runtime switch or install.
PROGRAMS = frozenset(
    'mise rtx asdf nvm n fnm volta nodenv nodeenv pyenv pyenv-virtualenv rbenv ruby-build '
    'ruby-install rvm chruby jenv sdk goenv gvm rustup rustup-init python-build'.split()
)
_PIP = frozenset({'pip', 'pip3', 'pipx'})
_PIP_RUNTIMES = frozenset({'nodeenv', 'pyenv', 'pyenv-win'})
_CONDA = frozenset({'conda', 'mamba', 'micromamba'})
_CONDA_RUNTIMES = frozenset({'python', 'nodejs', 'ruby', 'go', 'openjdk', 'rust'})
#: System package managers and the verb that installs.
_SYSTEM = {
    'apt': ('install',),
    'apt-get': ('install',),
    'apk': ('add',),
    'dnf': ('install',),
    'yum': ('install',),
    'brew': ('install', 'reinstall'),
}
_SYSTEM_RUNTIME = re.compile(
    r'^(python[23]?(\.\d+)?(-\S*)?|python@\S+|nodejs\S*|node(@\S+)?|golang\S*|go(@\S+)?|'
    r'openjdk\S*|temurin\S*|default-j[dr]k\S*|ruby\S*|rustc|cargo|rust(@\S+)?)$'
)
_JS_PACKAGES = frozenset({'n', 'node', 'nvm', 'fnm', 'volta'})
_JS_INSTALL = {'npm': ('install', 'i', 'add'), 'pnpm': ('add', 'install', 'i'), 'yarn': ('add',)}
_JS_RUNNERS = frozenset({'npx', 'pnpx', 'bunx'})
#: Where runtimes and their installers are downloaded from, as `host/path`.
_DIST = re.compile(
    r'^(?:nodejs\.org/dist|go\.dev/dl|golang\.org/dl|dl\.google\.com/go|static\.rust-lang\.org'
    r'|sh\.rustup\.rs|win\.rustup\.rs|cache\.ruby-lang\.org|(?:www\.)?python\.org/ftp'
    r'|github\.com/(?:astral-sh|indygreg)/python-build-standalone|api\.adoptium\.net'
    r'|github\.com/adoptium|mise\.run|mise\.jdx\.dev|get\.sdkman\.io|pyenv\.run|get\.rvm\.io'
    r'|get\.volta\.sh|fnm\.vercel\.app|raw\.githubusercontent\.com/(?:nvm-sh|pyenv|rbenv|rvm'
    r'|asdf-vm|jdx)|github\.com/(?:pyenv|rbenv|nvm-sh|rvm|asdf-vm|jdx/mise|jdx/ruby|schniz/fnm'
    r'|volta-cli|tj/n)|(?:deb|rpm)\.nodesource\.com|bun\.sh/install)(?:[/?#:]|$)',
    re.I,
)
_DOWNLOADERS = frozenset({'curl', 'wget', 'aria2c'})
_SHELLS = frozenset({'sh', 'bash', 'zsh', 'dash', 'ksh'})
_OPERATORS = frozenset({'|', '||', '&&', ';', '&', '|&', '(', ')', ';;'})
#: A runtime's source or binary tarball: `Python-3.9.5.tgz`, `node-v18.20.8-linux-x64.tar.xz`,
#: `ruby-3.1.4.tar.gz`, `go1.21.6.linux-amd64.tar.gz`, `jdk-17_linux-x64_bin.tar.gz`.
_RUNTIME_ARCHIVE = re.compile(
    r'^(?:python-|pypy\d*\.?\d*-v?|ruby-|node-v|go|openjdk-?|jdk-?|rust-)\d+(?:[._]\d+)*'
    r'.*\.(?:tgz|tar|tar\.(?:gz|xz|bz2|zst)|txz|zip)$',
    re.I,
)
#: The folder such a tarball unpacks to: `Python-3.9.5`, `ruby-3.1.4`, `node-v18.20.8`, `go`.
_RUNTIME_DIR = re.compile(
    r'^(?:python|pypy\d*-v|ruby|node-v)-?\d+\.\d+(?:\.\d+)?(?:[a-z]+\d*)?$', re.I
)
#: Files only a runtime's own source tree has: CPython, CRuby, Node, Go.
_SOURCE_MARKERS = (
    ('Include/Python.h', 'Python/ceval.c'),
    ('include/ruby.h', 'ruby.c'),
    ('src/node.cc', 'node.gyp'),
    ('src/cmd/go', 'src/runtime/runtime.go'),
)
#: uv commands where `--python X` fetches X when it is missing (`uv python` is caught above).
_UV_PYTHON = frozenset({'venv', 'run', 'sync', 'tool', 'init', 'lock', 'add', 'pip'})


def _name(spec: str) -> str:
    """The package a spec names: `nodeenv==1.8` -> nodeenv, `conda-forge::python=3.9` -> python."""
    spec = spec.rpartition('::')[2]
    return re.split(r'[=<>~!\[ @]', spec, maxsplit=1)[0].lower() if spec else ''


def _positional(tokens: list) -> list:
    return [t for t in tokens if not t.startswith('-')]


def _dist(token: str) -> str:
    """The host of a runtime download URL in `token`, or ''."""
    if '://' not in token and re.match(r'^[^@/]+@[^:/]+:', token):
        token = token.replace(':', '/', 1)  # git@github.com:pyenv/pyenv.git
    m = re.match(r'^(?:[a-z+]+://)?(?:[^@/]+@)?([^/?#]+)(.*)$', token, re.I)
    if not m or '.' not in m.group(1):
        return ''
    host = m.group(1).split(':')[0].lower()
    return host if _DIST.match(host + m.group(2)) else ''


def _shell_code(tokens: list) -> str | None:
    """The program a shell is handed as a string (`bash -lc "..."`), or None."""
    for i, t in enumerate(tokens[1:], 1):
        if t == '--' or not t.startswith('-'):
            return None
        if not t.startswith('--') and 'c' in t[1:]:
            return tokens[i + 1] if i + 1 < len(tokens) else None
    return None


def _segments(code: str) -> list:
    """The simple commands of a shell program, split at its operators. A program shlex cannot
    read (an open quote) is read as one command of its words."""
    lexer = shlex.shlex(code, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        words = list(lexer)
    except ValueError:
        return [code.split()]
    out, cur = [], []
    for w in words:
        if w in _OPERATORS:
            out.append(cur)
            cur = []
        else:
            cur.append(w)
    return [c for c in out + [cur] if c]


#: `<(...)`, `$(...)` and backticks: a command run inside another (`bash <(curl ...)`).
_SUBSTITUTED = re.compile(r'[<$]\(([^()]*)\)|`([^`]*)`')
#: A string literal in an interpreter's program: `os.system("curl ... | bash")`.
_LITERAL = re.compile(r'"((?:[^"\\]|\\.)*)"|\'((?:[^\'\\]|\\.)*)\'')
#: Interpreters and the flag that hands them a program as a string.
_INLINE = {'python': '-c', 'node': '-e', 'ruby': '-e', 'perl': '-e', 'deno': 'eval', 'bun': '-e'}


def _script(code: str, cwd: str) -> str:
    """The first runtime install among a shell program's commands, following its `cd`s, and
    the commands it substitutes into others."""
    for m in _SUBSTITUTED.finditer(code):
        form = _script(m.group(1) if m.group(1) is not None else m.group(2), cwd)
        if form:
            return form
    for seg in _segments(code):
        if _program(seg) == 'cd' and len(seg) > 1:
            cwd = os.path.join(cwd, seg[1]) if cwd else seg[1]
            continue
        form = runtime_install(seg, cwd)
        if form:
            return form
    return ''


def _source_tree(path: str) -> bool:
    """`path` is a language runtime's own source tree (`./configure` there builds Python): by
    its files, or -- inside a cage, where the path is the container's -- by its name."""
    if not path:
        return False
    if _RUNTIME_DIR.match(os.path.basename(os.path.normpath(path))):
        return True
    return any(all(os.path.exists(os.path.join(path, m)) for m in pair) for pair in _SOURCE_MARKERS)


def _flag_value(args: list, names: tuple) -> str | None:
    """The value of the first of `names` in `args` (`--python 3.9`, `--python=3.9`), or None."""
    for i, t in enumerate(args):
        name, eq, value = t.partition('=')
        if name in names:
            return value if eq else (args[i + 1] if i + 1 < len(args) else '')
    return None


def _fetches_python(value: str | None) -> bool:
    """A `--python` value names a version to resolve -- and fetch -- not an interpreter's path."""
    return value is not None and '/' not in value and '\\' not in value


def runtime_install(tokens: list, cwd: str = '') -> str:
    """The form named in the refusal (`` `mise install` ``), or '' when `tokens` is not a
    runtime install. `tokens`: one command's argv, already unwrapped (`classify` judges each
    command a wrapper runs). `cwd`: where it runs, to tell a runtime's source tree."""
    tokens = [str(t) for t in tokens or ()]
    lead = 0
    while lead < len(tokens) and re.match(r'^[A-Za-z_][A-Za-z0-9_]*=', tokens[lead]):
        lead += 1
    if lead:
        # `GOTOOLCHAIN=auto go build`: the assignments are an `env` in front of the command.
        return runtime_install(['env', *tokens[:lead]], cwd) or (
            runtime_install(tokens[lead:], cwd) if tokens[lead:] else ''
        )
    program = _program(tokens).lower()
    args = tokens[1:]
    pos = _positional(args)
    sub = pos[0] if pos else ''
    if program in _SHELLS:
        code = _shell_code(tokens)
        if code:
            return _script(code, cwd)
    inline = _INLINE.get(re.sub(r'[\d.]+$', '', program))
    if inline and inline in args[:-1]:
        code = args[args.index(inline) + 1]
        for m in _LITERAL.finditer(code):
            form = _script(m.group(1) if m.group(1) is not None else m.group(2), cwd)
            if form:
                return form
    if program in ('export', 'declare', 'typeset', 'set'):
        return runtime_install(['env', *(a for a in args if '=' in a)], cwd)
    if program in ('configure', 'make', 'gmake') and _source_tree(
        os.path.dirname(os.path.join(cwd, tokens[0])) if program == 'configure' else cwd
    ):
        return f"`{program}` in a language runtime's source tree"
    if program in ('tar', 'unzip', 'bsdtar'):
        hit = next((a for a in args if _RUNTIME_ARCHIVE.match(os.path.basename(a))), '')
        if hit:
            return f'`{program}` of {os.path.basename(hit)}'
    if (
        program == 'uv'
        and sub in _UV_PYTHON
        and _fetches_python(_flag_value(args, ('--python', '-p')))
    ):
        return f'`uv {sub} --python`'
    if program == 'uvx' and _fetches_python(_flag_value(args, ('--python', '-p'))):
        return '`uvx --python`'
    if (
        program == 'poetry'
        and pos[:2] == ['env', 'use']
        and _fetches_python(pos[2] if len(pos) > 2 else '')
    ):
        return '`poetry env use`'
    if program in ('poetry', 'pdm', 'hatch', 'rye') and sub == 'python':
        return f'`{program} python`'
    if program == 'rye' and sub in ('toolchain', 'fetch', 'pin'):
        return f'`rye {sub}`'
    if program == 'pdm' and sub == 'use' and _fetches_python(pos[1] if len(pos) > 1 else ''):
        return '`pdm use`'
    if program.startswith('python') and args[:1] == ['-m'] and len(args) > 1:
        if args[1] in _PIP_RUNTIMES:
            return f'`python -m {args[1]}`'
    if program == 'npm' and sub in ('exec', 'x'):
        packages = [
            t.partition('=')[2] if '=' in t else (args[i + 1] if i + 1 < len(args) else '')
            for i, t in enumerate(args)
            if t.partition('=')[0] in ('--package', '-p')
        ]
        if len(pos) > 1 and '@' in pos[1][1:]:
            packages.append(pos[1])
        if any(_js_name(p) in _JS_PACKAGES for p in packages):
            return f'`npm {sub} node`'
    if program == 'bun' and sub == 'x' and len(pos) > 1 and _js_name(pos[1]) in _JS_PACKAGES:
        return f'`bun x {pos[1]}`'
    if program in PROGRAMS:
        if args in (['--version'], ['-v'], ['-V'], ['version']):
            return ''
        return f'`{program} {sub}`' if sub else f'`{program}`'
    if re.fullmatch(r'go\d+\.\d+(\.\d+)?', program) and sub == 'download':
        return f'`{program} download`'
    if program == 'uv' and sub == 'python':
        return '`uv python`'
    if program == 'pnpm' and sub == 'env':
        return '`pnpm env`'
    if program == 'go':
        if sub in ('install', 'run') and any(p.startswith('golang.org/dl/') for p in pos[1:]):
            return f'`go {sub} golang.org/dl/...`'
        if sub == 'toolchain':
            return '`go toolchain`'
        if sub == 'get' and any(_name(p) in ('go', 'toolchain') for p in pos[1:]):
            return '`go get toolchain`'
        if sub == 'env' and '-w' in args:
            hit = next((a for a in args if a.startswith('GOTOOLCHAIN=')), '')
            if hit and hit.partition('=')[2] not in ('local', ''):
                return f'`go env -w {hit}`'
    if program == 'env':
        for t in args:
            name, eq, value = t.partition('=')
            if eq and name == 'GOTOOLCHAIN' and value not in ('local', ''):
                return f'`GOTOOLCHAIN={value}`'
    pip_args = None
    if program in _PIP or (program == 'uv' and sub == 'pip'):
        pip_args = pos[1:] if program == 'uv' else pos
    elif program.startswith('python') and args[:2] == ['-m', 'pip']:
        pip_args = _positional(args[2:])
    if pip_args and pip_args[0] in ('install', 'run'):
        hit = next((p for p in pip_args[1:] if _name(p) in _PIP_RUNTIMES), '')
        if hit:
            return f'`pip install {_name(hit)}`'
    if program == 'pipx' and sub == 'run' and _fetches_python(_flag_value(args, ('--python',))):
        return '`pipx run --python`'
    if program == 'pixi' and sub in ('add', 'install', 'global'):
        hit = next((p for p in pos[1:] if _name(p) in _CONDA_RUNTIMES), '')
        if hit:
            return f'`pixi {sub} {_name(hit)}`'
    if program in _CONDA and sub in ('create', 'install'):
        hit = next((p for p in pos[1:] if _name(p) in _CONDA_RUNTIMES), '')
        if hit:
            return f'`{program} {sub} {_name(hit)}`'
    if program in _SYSTEM and sub in _SYSTEM[program]:
        hit = next((p for p in pos[1:] if _SYSTEM_RUNTIME.match(p.lower()) or p in PROGRAMS), '')
        if hit:
            return f'`{program} {sub} {hit}`'
    if program in _JS_INSTALL and sub in _JS_INSTALL[program]:
        hit = next((p for p in pos[1:] if _js_name(p) in _JS_PACKAGES), '')
        if hit:
            return f'`{program} {sub} {hit}`'
    if program in _JS_RUNNERS or (program in ('pnpm', 'yarn') and sub == 'dlx'):
        runs = pos[1:] if sub == 'dlx' else pos
        if runs and _js_name(runs[0]) in _JS_PACKAGES:
            return f'`{program} {runs[0]}`'
    if program in _DOWNLOADERS or (program == 'git' and 'clone' in pos):
        host = next((h for h in map(_dist, args) if h), '')
        if host:
            return f'`{program}` from {host}'
    return ''


def _js_name(spec: str) -> str:
    """`node@18` -> node; `@types/node` stays itself."""
    if spec.startswith('@'):
        return spec
    return spec.split('@', 1)[0].lower()
