"""The OS sandbox around every command setup runs on a laptop (R439): macOS Seatbelt.

The classifier and the grants decide what setup ASKS about; they read argv and a script's lines,
and a program can still do what no argv shows. So on the laptop every command runs inside a
Seatbelt profile that holds whatever it does, in Auto and in Manual:

- WRITE only the project folder, this run's own temp dir (`TMPDIR`/`TMP`/`TEMP` point at it)
  and package caches. Never a launcher or rc file a later shell would run (`~/.nvm/nvm.sh`,
  `~/.zshrc`, `~/.docker/cli-plugins`, LaunchAgents), and never Varic's runtime store
  (`VARIC_RUNTIME_STORE`): every command may read and run what is in it, none may write it.
  Only Varic's own pre-step, which is not sandboxed, installs a runtime (R743).
- READ nothing in the credential folders and token files, and no file contents in Documents,
  Desktop, Downloads, ~/Library or ~/.config beyond what toolchains need.

NOT a guard against the docker daemon: a container's mounts are made by the daemon, outside
this sandbox, so `grants`' mount checks stay the guard there.

Where `sandbox-exec` is missing (not macOS), commands run as before; `available()` says so and
the caller logs it. Stdlib only.
"""

from __future__ import annotations

import json
import os
import shutil
import sys

from setup_core.registry import FILES as LOGIN_FILES

#: Credentials and tokens: no read, no write. A private registry's login (~/.npmrc) is read
#: only after its own yes for the run (`logins`, `setup_core.registry`), and never written.
SECRETS = (
    '.ssh',
    '.aws',
    '.azure',
    '.gnupg',
    '.kube',
    '.config/gh',
    '.config/gcloud',
    '.docker/config.json',
    'Library/Keychains',
    '.netrc',
    '.git-credentials',
    '.npmrc',
    '.yarnrc',
    '.yarnrc.yml',
    '.pypirc',
    '.claude',
    '.claude.json',
    # Varic's own data: the orchestrator store and its sealed keys.
    '.varic',
)
#: Personal files: their contents are not a command's to read (their names and sizes are, so
#: tools walking a path still work).
PRIVATE = ('Documents', 'Desktop', 'Downloads', 'Library', '.config')
#: Inside `PRIVATE`, what toolchains read.
PRIVATE_READABLE = ('Library/Caches', 'Library/Developer', '.config/git')
#: Under HOME, what installs write: caches only. A runtime install is never a command's to do.
#: Not `~/.local/share/uv`: that is uv's managed Pythons and tools, never its cache
#: (`~/.cache/uv`), so leaving it out denies a `uv python` download on its own.
WRITABLE = (
    '.npm',
    '.cache',
    'Library/Caches',
    '.pnpm-store',
    'Library/pnpm',
    '.local/share/pnpm',
    '.yarn/berry',
    '.bun/install/cache',
    '.cargo/registry',
    '.gradle/caches',
    '.gradle/wrapper',
    '.m2/repository',
    '.m2/wrapper',
    '.nvm/.cache',
    '.docker/buildx',
)
#: Folders a fresh machine does not have yet, whose `WRITABLE` subtrees a build writes: the
#: folder itself may be made (a literal, not its contents), or `./mvnw` cannot start.
PARENTS = ('.m2', '.gradle')
#: Never written, whatever else allows it: what a later shell or login runs.
NEVER_WRITTEN = (
    '.nvm/nvm.sh',
    '.docker/cli-plugins',
    '.zshrc',
    '.zshenv',
    '.zprofile',
    '.bashrc',
    '.bash_profile',
    '.profile',
    '.gitconfig',
    'Library/LaunchAgents',
)

#: What a denial looks like in a command's output.
DENIED = 'Operation not permitted'


def available() -> bool:
    return sys.platform == 'darwin' and bool(shutil.which('sandbox-exec'))


def _q(path: str) -> str:
    return '"' + path.replace('\\', '\\\\').replace('"', '\\"') + '"'


def _paths(paths) -> str:
    return '\n    '.join(f'(subpath {_q(p)})' for p in paths)


def git_dirs(root: str) -> list:
    """A git worktree's own gitdir (index, HEAD) and the repository it belongs to, or []."""
    try:
        with open(os.path.join(root, '.git'), encoding='utf-8') as fh:
            line = fh.readline().strip()
    except OSError:
        return []
    if not line.startswith('gitdir:'):
        return []
    gitdir = os.path.realpath(os.path.join(root, line.split(':', 1)[1].strip()))
    try:
        with open(os.path.join(gitdir, 'commondir'), encoding='utf-8') as fh:
            common = os.path.realpath(os.path.join(gitdir, fh.read().strip()))
    except OSError:
        common = ''
    return [p for p in (gitdir, common) if p]


def toolchains(path: str) -> list:
    """Every PATH entry and the install it belongs to: a `bin` folder's prefix, a venv's root
    (its `pyvenv.cfg`) and the base interpreter its `home =` names."""
    out: list = []
    for entry in (path or '').split(os.pathsep):
        if not entry or not os.path.isdir(entry):
            continue
        d = os.path.realpath(entry)
        out.append(d)
        prefix = os.path.dirname(d) if os.path.basename(d) in ('bin', 'Scripts') else ''
        if not prefix:
            continue
        out.append(prefix)
        try:
            with open(os.path.join(prefix, 'pyvenv.cfg'), encoding='utf-8') as fh:
                cfg = fh.read()
        except OSError:
            continue
        for line in cfg.splitlines():
            key, _, value = line.partition('=')
            if key.strip() == 'home' and value.strip():
                base = os.path.realpath(value.strip())
                out.append(os.path.dirname(base) if os.path.basename(base) == 'bin' else base)
    return list(dict.fromkeys(out))


def _brew_prefix() -> str:
    brew = shutil.which('brew')
    return os.path.dirname(os.path.dirname(os.path.realpath(brew))) if brew else ''


def _parents(home: str) -> str:
    if not home:
        return ''
    real = os.path.realpath(home)
    return ''.join(f'\n    (literal {_q(os.path.join(real, p))})' for p in PARENTS)


def writable(root: str, home: str, tmpdir: str, *, brew: bool = False) -> list:
    """Every place a sandboxed command may write, resolved."""
    real = os.path.realpath
    places = [real(root), '/dev']
    if tmpdir:
        places.append(real(tmpdir))
    if home:
        places += [real(os.path.join(home, w)) for w in WRITABLE]
    gits = git_dirs(root)
    if gits:
        places.append(gits[0])
    if brew and _brew_prefix():
        # Only for `brew` itself, which runs only after its yes (or Auto's).
        places.append(_brew_prefix())
    return places


def profile(
    root: str,
    home: str,
    tmpdir: str = '',
    *,
    brew: bool = False,
    path: str = '',
    logins=(),
    helpers=(),
    store: str = '',
) -> str:
    """The Seatbelt profile for one command. Later rules win, so each exception follows the
    rule it narrows, and the credential rule comes last -- then only the registry logins
    granted this run (`logins`: 'npm', 'pip', 'docker') are handed back, for reading.
    `store`, Varic's runtime store, is readable (it sits under the private ~/Library) and its
    write deny is the LAST rule, so nothing allowed above -- brew, a login -- reopens it."""
    real = os.path.realpath
    lines = [
        '(version 1)',
        '(allow default)',
        f'(deny file-write*\n  (require-not (require-any\n    '
        f'{_paths(writable(root, home, tmpdir, brew=brew))}{_parents(home)})))',
    ]
    if home:
        h = real(home)
        at = [os.path.join(h, p) for p in PRIVATE]
        lines.append(f'(deny file-read-data\n    {_paths(at)})')
        back = [os.path.join(h, p) for p in PRIVATE_READABLE]
        back += [real(root), *(git_dirs(root)[1:])] + ([real(tmpdir)] if tmpdir else [])
        # The toolchains this command runs, wherever they live: read, never written. Only
        # those inside a private folder need it -- and an allow wider than one (`/` for a
        # PATH entry of `/bin`) would undo the deny above.
        private = [os.path.join(h, p) + os.sep for p in PRIVATE]
        back += [t for t in toolchains(path) if any((t + os.sep).startswith(p) for p in private)]
        back += [real(store)] if store else []
        lines.append(f'(allow file-read-data\n    {_paths(back)})')
        lines.append(f'(deny file-write*\n    {_paths(os.path.join(h, p) for p in NEVER_WRITTEN)})')
        lines.append(
            # `file-read-data` named as well: an allow naming it outranks a bare `file-read*`.
            f'(deny file-read* file-read-data file-write*\n    '
            f'{_paths(os.path.join(h, s) for s in SECRETS)})'
        )
        lines += _login_rules(h, logins, helpers)
    if store:
        lines.append(f'(deny file-write*\n    (subpath {_q(real(store))}))')
    return '\n'.join(lines) + '\n'


def _login_rules(h: str, logins, helpers) -> list:
    """READ of exactly the granted tools' login files; their writes denied again after it."""
    files = [os.path.join(h, f) for t in sorted(set(logins)) for f in LOGIN_FILES.get(t, ())]
    # A dotfiles manager links them elsewhere: the sandbox judges the file it lands on.
    files = list(dict.fromkeys([*files, *(os.path.realpath(f) for f in files)]))
    if not files:
        return []
    literal = '\n    '.join(f'(literal {_q(f)})' for f in files)
    rules = [f'(allow file-read* file-read-data\n    {literal})']
    if 'docker' in logins and helpers:
        # `credsStore: desktop|osxkeychain` keeps the token in the Keychain, and the helper
        # reads it there. Only that helper, by its own resolved path, may -- never the docker
        # CLI or anything the install runs. No helper found: no Keychain, config.json only.
        who = ' '.join(f'(process-path {_q(p)})' for p in helpers)
        rules.append(
            f'(allow file-read* file-read-data\n    (require-all '
            f'(subpath {_q(os.path.join(h, "Library/Keychains"))}) (require-any {who})))'
        )
    rules.append(f'(deny file-write*\n    {literal})')
    return rules


#: The docker credential helpers a granted docker login may run against the Keychain.
CRED_HELPERS = ('docker-credential-desktop', 'docker-credential-osxkeychain')


def cred_helpers(path: str, root: str, tmpdir: str) -> list:
    """Each helper on PATH or beside the `docker` there, resolved -- none a sandboxed command
    could have written itself. Beside it, because `docker-credential-desktop` hands the Keychain
    read to the `docker-credential-osxkeychain` in its own folder, which is often not on PATH."""
    found = [shutil.which(n, path=path or None) for n in ('docker', *CRED_HELPERS)]
    folders = dict.fromkeys(os.path.dirname(os.path.realpath(f)) for f in found if f)
    beside = [os.path.join(d, n) for d in folders for n in CRED_HELPERS]
    own = [os.path.realpath(p) + os.sep for p in (root, tmpdir) if p]
    out = []
    for helper in [*found[1:], *beside]:
        real = os.path.realpath(helper) if helper and os.access(helper, os.X_OK) else ''
        if real and not any((real + os.sep).startswith(o) for o in own):
            out.append(real)
    return list(dict.fromkeys(out))


#: Docker's own folders a login-free config links back to: where `docker compose` and
#: `docker buildx` are found, and where buildx keeps its builders (`WRITABLE`).
DOCKER_SHARED = ('cli-plugins', 'buildx')


def docker_config(tmpdir: str, home: str) -> str:
    """A docker config folder with no login in it and no credential helper, for a run not given
    the docker login. Without one the CLI falls back to the Keychain helper on every pull, a
    public image included, and the sandbox refusing that read fails the pull.

    The one `auths` entry is what stops the fallback: the CLI picks a default helper only for
    a config that names no login at all."""
    folder = os.path.join(tmpdir, 'docker-config')
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, 'config.json'), 'w', encoding='utf-8') as fh:
        json.dump({'auths': {'varic.invalid': {}}}, fh)
    for name in DOCKER_SHARED:
        theirs, link = os.path.join(home, '.docker', name), os.path.join(folder, name)
        if home and os.path.isdir(theirs) and not os.path.lexists(link):
            os.symlink(theirs, link)
    return folder


def wrap(argv: list, root: str, env: dict, logins=()) -> list:
    """`argv` inside the sandbox, or unchanged where there is none. `logins`: the registry
    logins granted this run."""
    if not available():
        return list(argv)
    program = os.path.basename(str(argv[0])) if argv else ''
    text = profile(
        root,
        env.get('HOME', ''),
        env.get('TMPDIR', ''),
        brew=program == 'brew',
        path=env.get('PATH', ''),
        logins=logins,
        helpers=(
            cred_helpers(env.get('PATH', ''), root, env.get('TMPDIR', ''))
            if 'docker' in logins
            else ()
        ),
        store=env.get('VARIC_RUNTIME_STORE', ''),
    )
    return ['sandbox-exec', '-p', text, *argv]
