"""Code the AGENT wrote is read before it runs (R439, round 3).

Auto trusts the project's own code -- its package scripts, Makefile, manage.py -- as Manual
always has. It does not trust a script written or changed during this setup: that is the road
around every refusal ("refused `rm`, so I wrote clean.sh"). So a script this run authored is
read line by line with the same classifier and grants; one line that would ask makes the whole
script ask, every time and in Auto too, on a card naming the script and that line. A clean script
runs as its commands would. A program varic cannot read line by line (Python, Node, a Makefile,
an awk file), or one too large to read, always asks.

WHOSE a file is (`_authored`) never rests on a timestamp the agent can set. Inside the project
it is the snapshot taken before any command ran (`tracked_guard.Originals`); in a folder a
package manager fills, it is whether a command of this run put a file there by name
(`placed`); outside the project, the kernel's change time.
"""

from __future__ import annotations

import os
import re
import shlex

from setup_core.ask_copy import always_asks
from setup_core.classify import classify, nested, unwrap
from setup_core.classify_rules import AWKS, GIT_WRITE, family
from setup_core.vocab import RUN
from setup_engine.shell_checks import INTERPRETERS
from setup_engine.tracked_guard import INSTALLED as _INSTALLED

SHELLS = frozenset({'sh', 'bash', 'zsh', 'dash', 'ksh'})
MAX_BYTES = 64 * 1024
MAX_DEPTH = 3
#: What a line may do that no argv shows: redirect, substitute, run in the background.
_OPAQUE = re.compile(r'[`<>]|\$\(')
_SPLIT = re.compile(r'\|\||&&|[|;&]')


#: Shell flags that take the next word as their value (`bash -o pipefail x.sh`).
_SHELL_VALUED = frozenset({'-o', '+o', '-O', '+O', '--rcfile', '--init-file'})
#: Programs that run a file a flag names, or one they find by name: `(flags, default names)`.
_RUNS_FILE = {
    **dict.fromkeys(
        ('make', 'gmake'),
        (('-f', '--file', '--makefile'), ('GNUmakefile', 'makefile', 'Makefile')),
    ),
    **dict.fromkeys((*AWKS, 'sed', 'gsed'), (('-f', '--file'), ())),
}
#: Files an interpreter runs BEFORE the one it was handed.
_ALSO_RUNS = {
    **dict.fromkeys(SHELLS, ('--rcfile', '--init-file')),
    **dict.fromkeys(
        ('node', 'nodejs', 'bun', 'tsx', 'ts-node'), ('-r', '--require', '--import', '--loader')
    ),
}
#: Programs whose job is putting a file somewhere: what `placed` reads the argv of.
_PLACERS = frozenset(
    'cp mv ln install rsync tee dd curl wget tar bsdtar unzip gunzip sed patch git scp'.split()
)
#: The ones that fill a whole folder, so everything under a folder they name is theirs.
_UNPACKS = frozenset({'tar', 'bsdtar', 'unzip', 'git'})
_WHOLE = _UNPACKS | {'mv', 'rsync', 'scp'}


def _name(argv0: str) -> str:
    return family(os.path.basename(str(argv0)))


def _flagged(argv: list, flags) -> str:
    """The value of the first of `flags`: `-f x`, `-fx` or `--file=x`. '' when absent."""
    for i, t in enumerate(argv[1:], 1):
        if t in flags:
            return argv[i + 1] if i + 1 < len(argv) else ''
        for flag in flags:
            if flag.startswith('--') and t.startswith(flag + '='):
                return t[len(flag) + 1 :]
            if not flag.startswith('--') and not t.startswith('--') and t.startswith(flag):
                return t[len(flag) :]
    return ''


def _inside(full: str, root: str) -> bool:
    """`full` is in a folder a package manager fills."""
    return bool(_INSTALLED & set(os.path.relpath(full, root).split(os.sep)))


def _recursive(c: list) -> bool:
    return any(
        t in ('--recursive', '--archive') or (t[:1] == '-' and t[1:2] != '-' and set(t) & {*'rRa'})
        for t in c[1:]
    )


def _only_reads(program: str, c: list) -> bool:
    """`git status`, `sed -n 1p x` and `tar tf x.tgz` put nothing anywhere."""
    if program == 'git':
        return not any(t in GIT_WRITE for t in c[1:])
    if program == 'sed':
        return not any(t.startswith(('-i', '--in-place')) for t in c[1:])
    if program in ('tar', 'bsdtar'):
        return not any(
            t in ('--extract', '--get')
            or ('x' in t and not t.startswith('--') and (t.startswith('-') or i == 0))
            for i, t in enumerate(c[1:])
        )
    return False


#: Compilers whose `-o` names the binary they write.
_COMPILERS = frozenset('cc gcc g++ c++ clang clang++ rustc'.split())
#: What a native binary starts with: ELF, Mach-O (both byte orders, 32/64, fat), PE.
_NATIVE = (
    b'\x7fELF',
    b'\xfe\xed\xfa',
    b'\xcf\xfa\xed\xfe',
    b'\xce\xfa\xed\xfe',
    b'\xca\xfe\xba\xbe',
    b'MZ',
)


def _outputs(c: list, cwd: str) -> list:
    """What a build command writes as a binary, resolved: `go build -o server` -> server,
    `go build ./cmd/api` -> api, `cargo build` -> target/, `cc -o app` -> app."""
    program = os.path.basename(c[0]) if c else ''
    pos = [t for t in c[1:] if not t.startswith('-')]
    out = _flagged(c, ('-o',)) if program in _COMPILERS or program == 'go' else ''
    if program == 'go' and pos[:1] == ['build']:
        if not out:
            pkgs = [p for p in pos[1:] if '...' not in p and not p.endswith('.go')]
            out = [os.path.basename(p.rstrip('/')) for p in pkgs] or [os.path.basename(cwd)]
            return [os.path.realpath(os.path.join(cwd, o)) for o in out]
    elif program == 'cargo' and pos[:1] in (['build'], ['b']):
        return [os.path.realpath(os.path.join(cwd, 'target'))]
    elif program not in _COMPILERS:
        return []
    return [os.path.realpath(os.path.join(cwd, out))] if out else []


def built(shell, full: str) -> bool:
    """`full` is a native binary a build command of this run named as its output: what the
    project's source compiled to, not a script setup wrote."""
    if not any(full == p or full.startswith(p + os.sep) for p in shell._built):
        return False
    try:
        with open(full, 'rb') as fh:
            return fh.read(4).startswith(_NATIVE)
    except OSError:
        return False


def placed(shell, argv: list, cwd: str) -> None:
    """Record where a command about to run puts files by name, when that is somewhere a
    package manager fills (`cp zz.sh node_modules/.bin/`), or anywhere under a folder an
    archive, a recursive copy or a move fills. What lands there is setup's, not installed."""
    root = os.path.realpath(shell.root)
    for c in nested(argv):
        program = os.path.basename(c[0]) if c else ''
        outputs = _outputs(c, cwd)
        if outputs:
            shell._built.update(outputs)
        if program not in _PLACERS or _only_reads(program, c):
            continue
        words = [
            w
            for t in c[1:]
            for w in (t, t.partition('=')[2], t[2:] if t[:1] == '-' else '')
            if w and not w.startswith('-')
        ]
        # `cp a b/` lands as `b/a`: the last word joined with each name before it.
        into = [os.path.join(words[-1], os.path.basename(w.rstrip('/'))) for w in words[:-1]]
        whole = program in _WHOLE or (program == 'cp' and _recursive(c))
        spots = [(w, whole) for w in (*words, *into)] + [(cwd, program in _UNPACKS)]
        for w, fills in spots:
            full = os.path.realpath(os.path.join(cwd, w))
            if fills or _inside(full, root):
                shell._placed.add(full)


def _operand(argv: list) -> str:
    """The file an interpreter is handed, past its flags; '' for inline code (`-c`)."""
    shell = _name(argv[0]) in SHELLS
    i = 1
    while i < len(argv):
        t = argv[i]
        if t == '--':
            return argv[i + 1] if i + 1 < len(argv) else ''
        if t in ('-c', '-e', '--eval', '-m') and not shell or (shell and t == '-c'):
            return ''
        if shell and t in _SHELL_VALUED:
            i += 2
            continue
        if t.startswith(('-', '+')):
            i += 1
            continue
        return t
    return ''


#: `find -exec sh {}`: which files run is decided by `find`, so none can be read ahead.
FIND_EXEC = 'find hands the files it picks to a program, and varic cannot read them ahead'


def _rcfile(argv: list) -> str:
    """The file `bash --rcfile X` or `node --require X` runs first, or ''."""
    flags = _ALSO_RUNS.get(_name(argv[0]))
    return _flagged(argv, flags) if flags else ''


def _module(argv: list, cwd: str) -> str:
    """The file `python -m name` runs when `name` is a module in the working folder, or ''."""
    if '-m' not in argv[1:-1]:
        return ''
    name = argv[argv.index('-m', 1) + 1].replace('.', os.sep)
    found = (name + '.py', os.path.join(name, '__main__.py'))
    return next((p for p in found if os.path.isfile(os.path.join(cwd, p))), '')


def _script(argv: list, cwd: str) -> str:
    """The file `argv` runs as a program, resolved, or ''."""
    first, program = str(argv[0]), _name(argv[0])
    if first in ('source', '.'):
        path = argv[1] if len(argv) > 1 else ''
    elif program in INTERPRETERS:
        path = _operand(argv) or _module(argv, cwd)
        if path and not os.path.isfile(os.path.join(cwd, path)):
            # A verb, not a file (`deno run x.ts`, `bun run x.ts`): the word after it.
            after = argv[argv.index(path) + 1 :]
            path = next((t for t in after if not t.startswith('-')), '')
    elif program in _RUNS_FILE:
        flags, defaults = _RUNS_FILE[program]
        if defaults:
            cwd = os.path.join(cwd, _flagged(argv, ('-C', '--directory')))
        # By the name on disk: a Mac's folder answers to `makefile` and `Makefile` alike.
        here = set(os.listdir(cwd)) if os.path.isdir(cwd) else set()
        path = _flagged(argv, flags) or next((p for p in defaults if p in here), '')
    elif '/' in first:
        path = first
    else:
        return ''
    full = os.path.realpath(os.path.join(cwd, path)) if path else ''
    return full if full and os.path.isfile(full) else ''


def _authored(shell, full: str) -> bool:
    """Setup's, not the project's: written by this run, or not one of the files the project
    had before it started. No modification time decides: `touch -t` and `cp -p` set those."""
    if full in shell._written:
        return True
    root = os.path.realpath(shell.root)
    if full != root and not full.startswith(root + os.sep):
        # The machine's own (`/opt/homebrew/bin/pnpm`), unless it arrived during this setup.
        try:
            st = os.stat(full)
        except OSError:
            return True
        return max(st.st_mtime, st.st_ctime) >= shell.started
    if _inside(full, root):
        # What a package manager installed is the project's; what a command named is not.
        return any(full == p or full.startswith(p + os.sep) for p in shell._placed)
    return not shell._originals.has(full)


def _is_shell(argv: list, full: str) -> bool:
    program = _name(argv[0])
    if program in SHELLS or argv[0] in ('source', '.'):
        return True
    if program in INTERPRETERS or program in _RUNS_FILE:
        return False
    try:
        with open(full, encoding='utf-8', errors='replace') as fh:
            first = fh.readline()
    except OSError:
        return False
    if first.startswith('#!'):
        return any(s in first for s in SHELLS)
    return full.endswith('.sh')


def _line_asks(shell, line: str, cwd: str, depth: int) -> str:
    """Why this line of a script would not run unasked, or ''."""
    if _OPAQUE.search(line):
        return line
    for part in _SPLIT.split(line):
        try:
            argv = shlex.split(part)
        except ValueError:
            return line
        if not argv:
            continue
        verdict, _ = classify(argv, repo_root=shell.root, scratch=shell._scratch)
        if verdict != RUN or always_asks(
            argv, root=shell.root, env=getattr(shell.machine, 'env', {})
        ):
            return line
        placed(shell, argv, cwd)
        inner = scan(shell, argv, cwd, depth + 1)
        if inner:
            return inner[1]
    return ''


def scan(shell, argv: list, cwd: str, depth: int = 0):
    """`(script, why)` when `argv` runs a script this run authored that may not run unasked;
    `(script, '')` for one that is clean; None when it runs no authored script. A launcher
    (`env`, `nohup`, `timeout`, `time`, ...) is looked through to what it runs."""
    inners = unwrap(argv)[1]
    if os.path.basename(argv[0]) == 'find' and any(
        _name(i[0]) in INTERPRETERS for i in inners if i
    ):
        return ' '.join(argv), FIND_EXEC
    rc = _rcfile(argv)
    if rc:
        found = scan(shell, [argv[0], rc], cwd, depth + 1)
        if found and found[1]:
            return found
    if inners:
        found = [scan(shell, inner, cwd, depth) for inner in inners]
        return next((f for f in found if f and f[1]), next((f for f in found if f), None))
    full = _script(argv, cwd)
    if not full or not _authored(shell, full) or built(shell, full):
        return None
    # Both sides resolved: /var and /private/var are one folder on a Mac.
    rel = os.path.relpath(full, os.path.realpath(shell.root))
    rel = full if rel.startswith(os.pardir) else rel
    if depth >= MAX_DEPTH:
        return rel, f'{rel} runs scripts nested too deep to read'
    if not _is_shell(argv, full):
        return rel, f'{rel} is a {os.path.basename(argv[0])} program varic cannot read line by line'
    try:
        if os.path.getsize(full) > MAX_BYTES:
            return rel, f'{rel} is too large to read'
        with open(full, encoding='utf-8') as fh:
            lines = fh.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return rel, f'varic cannot read {rel}'
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        # bash resolves a line's paths against the PROCESS's folder, not the script's.
        why = _line_asks(shell, line, cwd, depth)
        if why:
            return rel, why
    return rel, ''


def question(rel: str, why: str) -> str:
    """The card: which script, and the line that makes it ask."""
    if why == FIND_EXEC:
        return f'Let setup run `{rel[:60]}`? {FIND_EXEC.capitalize()}.'
    if why.startswith((rel, 'varic cannot')) or 'cannot read' in why or 'nested' in why:
        return f'Run `{rel}`, a script setup wrote? Varic cannot vouch for it: {why}.'
    return f'Run `{rel}`, a script setup wrote? It runs `{why}`.'
