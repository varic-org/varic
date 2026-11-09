"""What a project's own named command runs: a package.json script, a Makefile target's recipe.

`npm run db:fresh` and `make nuke` are the project's code, trusted as the project is -- but what
they run is judged like the direct form, so a reset or a migration behind a name is seen
(R439, round 3). Stdlib leaf, shared; reads files only.
"""

from __future__ import annotations

import json
import os
import re

_RUNNERS = frozenset({'npm', 'pnpm', 'yarn', 'bun'})
#: npm's own verbs that are scripts too.
_NPM_SCRIPTS = frozenset({'start', 'test', 'stop', 'restart'})
_PM_VERBS = frozenset(
    'install i ci add remove rm update up upgrade exec dlx x create init link unlink publish '
    'pack audit outdated why list ls config set info view'.split()
)


def _read(path: str) -> str:
    try:
        with open(path, encoding='utf-8', errors='replace') as fh:
            return fh.read(200_000)
    except OSError:
        return ''


def _package_script(program: str, args: list, root: str) -> str:
    names = [a for a in args if not a.startswith('-')]
    if not names:
        return ''
    if names[0] in ('run', 'run-script'):
        name = names[1] if len(names) > 1 else ''
    elif program == 'npm':
        name = names[0] if names[0] in _NPM_SCRIPTS else ''
    else:
        name = '' if names[0] in _PM_VERBS else names[0]
    if not name:
        return ''
    try:
        scripts = json.loads(_read(os.path.join(root, 'package.json')) or '{}').get('scripts')
    except ValueError:
        return ''
    return str(scripts.get(name) or '') if isinstance(scripts, dict) else ''


def _make_target(args: list, root: str) -> str:
    targets = [a for a in args if not a.startswith('-') and '=' not in a]
    if not targets:
        return ''
    text = _read(os.path.join(root, 'Makefile')) or _read(os.path.join(root, 'makefile'))
    out = []
    for target in targets:
        m = re.search(rf'^{re.escape(target)}\s*:[^=\n]*\n((?:\t[^\n]*\n?)*)', text, re.M)
        if m:
            out.append(m.group(1))
    return '\n'.join(out)


def body(argv, root: str) -> str:
    """The text of the script or target `argv` runs by name, or ''."""
    tokens = [str(a) for a in argv or []]
    if not tokens or not root:
        return ''
    program = os.path.basename(tokens[0])
    if program in _RUNNERS:
        return _package_script(program, tokens[1:], root)
    if program in ('make', 'gmake'):
        return _make_target(tokens[1:], root)
    return ''
