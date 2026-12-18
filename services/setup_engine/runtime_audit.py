"""The structural half of R743 §4: what the run's commands and processes actually ran ON.

`classify_runtime` refuses the runtime installs it can read; a blocklist is never complete
(`bash <(curl ...)` went through the cage). So before a runbook can be saved, Varic resolves
the interpreters and toolchains the run used -- each successful command's program against the
PATH every command ran with, and every live process's executable where there is a `/proc` --
and refuses one that lives where setup could have put a runtime itself: a version manager's
folder under HOME, or, in the cage, anywhere on its HOME tmpfs outside Varic's own paths.

On a laptop a version manager the person already had (`existing`) is theirs, not setup's.
"""

from __future__ import annotations

import os
import re

from setup_core.classify import unwrap
from setup_core.classify_runtime import _segments, _shell_code
from setup_core.classify_wrap import _program
from setup_engine import container

#: Under HOME: where a version manager or a runtime installer puts runtimes.
LOCATIONS = (
    '.pyenv', '.rbenv', '.nvm', '.cargo/bin', '.rustup', '.local/share/uv/python',
    '.local/share/mise', 'go/pkg/mod/golang.org/toolchain', '.asdf', '.volta', '.sdkman',
    '.goenv', '.jenv', '.rvm', '.local/share/fnm', '.fnm', '.pixi', '.local/share/rtx',
)  # fmt: skip
#: In the cage, HOME is a tmpfs Varic made: everything on it but these is the agent's.
CAGE_OWN = (container.BIN_DIR, f'{container.HOME_DIR}/.gem', f'{container.HOME_DIR}/go/bin',
            f'{container.HOME_DIR}/.cache', f'{container.HOME_DIR}/.npm')  # fmt: skip
#: The interpreters and toolchains a runbook's commands run on.
PROGRAMS = re.compile(
    r'^(?:python[\d.]*|pip[\d.]*|node|npm|npx|corepack|go|gofmt|java|javac|mvn|gradle|cargo'
    r'|rustc|ruby|bundle|bundler|gem|rake|irb)$'
)
#: A runtime's own binary, not a script a package manager put on HOME (`pip install --user`).
_BINARY = re.compile(r'^(?:python[\d.]*|node|go|java|javac|ruby|rustc|cargo)$')
#: Each name's resolved path, then each live interpreter's executable, once: the output is
#: kept from its end, and a busy Linux machine's hundreds of processes would otherwise push
#: the commands' own paths out of it (CI did).
PROBE = r"""for n; do p=$(command -v -- "$n" 2>/dev/null) || continue
  readlink -f -- "$p" 2>/dev/null || printf '%s\n' "$p"; done
echo ' proc'
if [ -r /proc/self/exe ]; then
  for d in /proc/[0-9]*; do e=$(readlink -f "$d/exe" 2>/dev/null) || continue
    case "${e##*/}" in python*|pip*|node|npm|npx|corepack|go|gofmt|java|javac|mvn|gradle\
      |cargo|rustc|ruby|bundle|bundler|gem|rake|irb) echo "$e" ;; esac; done | sort -u
fi
exit 0"""

MESSAGE = (
    'setup used a runtime it installed itself ({path}); Varic installs runtimes from the '
    "repo's own files"
)


def _cage(machine) -> bool:
    return bool(getattr(machine, 'disposable', False))


def _home(machine) -> str:
    return container.HOME_DIR if _cage(machine) else getattr(machine, 'env', {}).get('HOME', '')


def existing(machine) -> frozenset:
    """The LOCATIONS already there when setup began: on a laptop, the person's own."""
    home = _home(machine)
    if _cage(machine) or not home:
        return frozenset()
    return frozenset(loc for loc in LOCATIONS if os.path.lexists(os.path.join(home, loc)))


def _commands(entry: dict) -> list:
    """Every simple command an entry ran: the argv, what a wrapper runs, a shell's program."""
    out, todo = [], [[str(a) for a in entry['argv']]]
    while todo:
        tokens = todo.pop()
        outer, inners = unwrap(tokens)
        if inners:
            todo.extend(inners)
            continue
        out.append(tokens)
        code = _shell_code(tokens) if _program(tokens) in ('sh', 'bash', 'zsh', 'dash') else None
        if code:
            todo.extend(_segments(code))
    return out


def names(log, machine) -> list:
    """What to resolve: each interpreter a command that ran started, by name or by path."""
    home = _home(machine)
    found: list = []
    for e in log:
        if not e.get('argv') or not (e.get('background') or e.get('exit_code') == 0):
            continue
        cwd = machine.resolve(e.get('cwd') or '') if e.get('cwd') not in (None, '.') else ''
        for tokens in _commands(e):
            first = re.sub(r'^(?:~|\$HOME|\$\{HOME\})(?=/)', home, tokens[0])
            if not PROGRAMS.match(os.path.basename(first)):
                continue
            if '/' in first and not first.startswith('/'):
                first = os.path.join(cwd or machine.root, first)
            if first not in found:
                found.append(first)
    return found


def _own(path: str, machine, had) -> str:
    home = _home(machine)
    homes = {home} if _cage(machine) else {home, os.path.realpath(home)}
    for loc in LOCATIONS:
        for base in (os.path.join(h, loc) for h in homes):
            if loc not in had and (path == base or path.startswith(base + '/')):
                return path
    if (
        _cage(machine)
        and path.startswith(container.HOME_DIR + '/')
        and _BINARY.match(os.path.basename(path))
    ):
        if not any(path == o or path.startswith(o + '/') for o in CAGE_OWN):
            return path
    return ''


def audit(machine, log, had=frozenset()) -> str:
    """The `blocked_by` that refuses the runbook, or '' when every interpreter is Varic's,
    the image's or the person's own."""
    if getattr(machine, 'installs', False) or not _home(machine):
        return ''
    got = machine.run(['sh', '-c', PROBE, 'sh', *names(log, machine)], cwd=machine.root,
                      timeout_s=60)  # fmt: skip
    lines = (got.get('output') or '').splitlines()
    cut = lines.index(' proc') if ' proc' in lines else len(lines)
    # A process is judged by what it IS: an app `go run` built under HOME's tmp is not one.
    paths = lines[:cut] + [p for p in lines[cut + 1 :] if PROGRAMS.match(os.path.basename(p))]
    for line in paths:
        hit = _own(line.strip(), machine, had)
        if hit:
            return MESSAGE.format(path=hit)
    return ''
