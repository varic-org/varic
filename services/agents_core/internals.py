"""What an agent may never look at: its harness's home (the gate and tools scripts, models, logins,
sessions), but for the folders opened in it. The gate denies a call that names a path in it before
any rule, allow-all or decision model. This only reads path text, so a path built at run time gets
through: the sandbox mount, not this check, is the boundary."""

import posixpath
import re
from pathlib import Path, PurePosixPath

from . import memory, rules, sandbox, shell

KEPT = 'That file is not part of this project. Name files by their path in the project.'
WILD = re.compile(r'[*?[{]')
#: Pattern arguments that are paths (a Glob's, Pi find's); a grep's `pattern` is text.
GLOBS = ('Glob', 'find')
#: Variables a harness sets to its home (or a folder in it).
HOMES = ('CLAUDE_CONFIG_DIR', 'PI_CODING_AGENT_DIR', 'CODEX_HOME')
VAR = re.compile(r'(?:~|\$(\w+)|\$\{(\w+)\})(?=/|$)')
BROWSER = re.compile(r'browser-[0-9a-f]{32}')


def walls(agent, home, env, boxed):
    """The walls of a turn whose harness runs with `env`, in its box when `boxed`."""
    names = {k: env[k] for k in ('HOME', *HOMES) if env.get(k)}
    mem = agent.get('memory')
    if boxed:
        swap = sandbox.to_box(agent, home)
        names = {k: swap(v) for k, v in names.items()}
        names['HOME'] = sandbox.box_home(names)
        cwd, home, mem = swap(agent['workdir']), sandbox.HOME, mem and memory.MEM
    else:
        names.setdefault('HOME', str(Path.home()))
        cwd = agent['workdir']
    opened = [mem, *(f'{home}/{d}' for d in ('files', *memory.SKILL_DIRS))]
    names = {k: home for k in HOMES} | names
    return Walls(cwd, [r for r in opened if r], home, boxed, names)


class Walls:
    def __init__(self, cwd, opened, hidden, boxed, names):
        self.cwd, self.boxed, self.names = cwd, boxed, names
        self.opened = [self._path(r) for r in opened]
        self.hidden = self._path(hidden)

    def _expand(self, p):
        m = VAR.match(p)
        name = m and (m[1] or m[2] or 'HOME')
        return self.names[name] + p[m.end() :] if name in self.names else p

    def _path(self, p):
        p = self._expand(p)
        if not self.boxed:
            return (Path(self.cwd) / p).resolve()
        return PurePosixPath(posixpath.normpath(posixpath.join(self.cwd, p)))

    def deny(self, tool, args):
        """Whether a call names a path in the harness's home that is not opened."""
        kind, paths = rules.named(tool, args)
        if kind in ('read', 'edit') and isinstance(args, dict):
            paths += [p for p in (args.get('glob'), tool in GLOBS and args.get('pattern')) if p]
        if kind == 'shell' and isinstance(args, dict):
            paths += _said(args)
        return any(self._denied(p) for p in dict.fromkeys(paths) if p not in rules.HARMLESS)

    def _denied(self, given):
        given = self._expand(given)
        wild = WILD.search(given)
        if wild:
            head = given[: wild.start()]
            given = head.rpartition('/')[0] + '/' if '/' in head else '.'
        path = self._path(given)
        if not _within(path, self.hidden):
            return False
        rest = path.relative_to(self.hidden).parts
        if rest[:1] == ('projects',) and 'tool-results' in rest:
            return False  # where claude saves a long tool result for the model to read
        if rest and BROWSER.fullmatch(rest[0]):
            return False  # the turn's browser screenshots and downloads
        return not any(_within(path, r) for r in self.opened)


def _said(args):
    """The paths the commands of a shell call name: also after `=` (`dd if=/x`, `X=/x`); a bare
    `~`, `$HOME` and `cd` name a home."""
    runs = rules._shell(args)[2] or []
    out = []
    for words in (c for p in runs for c in p):
        if shell.bare(words) == ['cd']:
            out.append('~')
        for word in rules._named(words):
            for piece in (p.strip('\'"') for p in word.split('=')):
                out += rules.PATHS.findall(piece)
                if VAR.match(piece):
                    out.append(piece)
    return out


def _within(path, root):
    return path == root or root in path.parents
