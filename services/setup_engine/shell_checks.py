"""What the setup shell checks around one command, apart from the classifier: an env prefix
that changes what runs, a script this run wrote handed to an interpreter, tracked files a command
changed, and the message's limits (`budget`) plus a plane's own guard before it, the failure
reading after it, and a private registry's login card (`registry_login`) after a failure. Split
from `shell.py` at the 500-line wall.
"""

from __future__ import annotations

import os

from setup_core.container_argv import parse
from setup_core.grants import writes_outside
from setup_core.redact import unsafe_name
from setup_engine import registry_login
from setup_engine.budget import _probing as probing

#: Programs that run a FILE they are handed as their program. A file this run wrote itself is
#: a program varic never read, exactly like the string after `node -e`, so it asks the same.
INTERPRETERS = frozenset(
    'node nodejs deno bun tsx ts-node python python2 python3 ruby perl php sh bash zsh dash'.split()
    + 'ksh fish osascript lua Rscript julia swift elixir expect tclsh'.split()
)


def unsafe_env(argv: list) -> str:
    """Why an `env NAME=value ...` prefix may not run, or ''. A name like NODE_OPTIONS or
    LD_PRELOAD changes WHAT runs, so it is a program varic has not read."""
    if os.path.basename(argv[0]) != 'env':
        return ''
    for t in argv[1:]:
        if t.startswith('-'):
            continue
        name, eq, _ = t.partition('=')
        if not eq:
            return ''
        if unsafe_name(name) or not name.replace('_', 'a').isalnum() or name[0].isdigit():
            return unsafe_name(name) or f'`{name}` is not an environment variable name'
    return ''


def drift(guard, entry: dict, allowed: bool) -> tuple[str, dict]:
    """Tracked files the command changed: put back unless the person allowed this very
    command. Returns what the agent is told and the step row's note."""
    files = guard.changed()
    if not files:
        return '', {}
    entry['changed_tracked'] = files
    names = ', '.join(files[:10]) + (f' and {len(files) - 10} more' if len(files) > 10 else '')
    if allowed:
        guard.keep(files)
        return (
            f'\n\nThis changed tracked files ({names}); this command was allowed, '
            'so they stay changed.',
            {'why': f'changed {names} (you allowed it)'},
        )
    failed = guard.restore(files)
    entry['restored'] = [f for f in files if f not in failed]
    back = f' Could not put back: {", ".join(failed)}.' if failed else ''
    return (
        f'\n\nVARIC PUT BACK tracked files this changed: {names}.{back} Setup must not '
        "change the project's code or its declared dependencies. Install from the lockfile "
        'as it is; if the project truly cannot run without a code change, ask with ask_user.',
        {'why': f'changed tracked files ({names}); put back'},
    )


#: A write outside the project on the laptop: the sandbox would stop it, so a card offering
#: Allow would mean nothing. Refused, and said as what it is.
SANDBOX_KEEPS = (
    "setup's sandbox keeps changes inside the project, so varic will not ask to write outside "
    'it. Keep what it writes in the project folder'
)


def outside_write(shell, argv: list) -> str:
    """Why this write outside the project is refused without a card, or ''."""
    sandboxed = getattr(shell.machine, 'sandboxed', False)
    if sandboxed and not getattr(shell.machine, 'disposable', False):
        return SANDBOX_KEEPS if writes_outside(argv, shell.root) else ''
    return ''


def before(shell, argv: list) -> str:
    """Why this command may not run at all, said before it is classified, or ''."""
    spent = shell.budget.before(argv) if shell.budget is not None else ''
    return spent or (shell.guard(argv) if shell.guard is not None else '')


#: Container verbs that only read what is already running.
_LOOKS = frozenset({'logs', 'ps'})


def waits(argv: list) -> bool:
    """Waiting or looking, not doing: a pause, a poll of what setup itself started, a read of
    a container's log or state. A long migration is watched with dozens of these; counted as
    work they spent the message's shell calls before the app was reached."""
    program = os.path.basename(str(argv[0])) if argv else ''
    if program == 'sleep' or probing(argv):
        return True
    read = parse([str(a) for a in argv]) if program in ('docker', 'podman') else None
    return bool(read) and read['verb'] in _LOOKS and not read['renews']


_PROJECT_FLAGS = ('-p', '--project-name')


def own_project(argv: list, name: str) -> list:
    """`argv` without a compose `-p` / `--project-name` that names THIS run's own project.

    Varic already sets that name for every command (`COMPOSE_PROJECT_NAME`), so the flag
    changes nothing -- but a `-p` is what aims a container tool at somebody else's project,
    and with it on, the run was asked whether to act on "another project": its own. Only the
    exact name, only on a container command typed plainly; any other `-p` is judged as ever."""
    tokens = [str(a) for a in argv or []]
    if not name or not tokens or os.path.basename(tokens[0]) not in ('docker', 'docker-compose'):
        return tokens
    out, i = [tokens[0]], 1
    while i < len(tokens):
        t = tokens[i]
        flag, eq, value = t.partition('=')
        if t in _PROJECT_FLAGS and i + 1 < len(tokens) and tokens[i + 1] == name:
            i += 2
        elif eq and flag == '--project-name' and value == name:
            i += 1
        else:
            out.append(t)
            i += 1
    return out


def after(shell, argv: list, result: dict, cwd: str = '') -> tuple[str, dict]:
    """`(text for the agent, fields for the step row)` once a foreground command ran."""
    if waits(argv):
        # The conversation's own limit still counts it, and a `sleep` still runs the clock.
        shell.uncount(total=False)
    if shell.budget is None:
        return '', {}
    shell.budget.ran(argv, result.get('duration_s') or 0)
    text, seen = shell.budget.after(
        argv,
        result.get('exit_code'),
        result.get('output') or '',
        lambda probe: shell._probe(probe, cwd),
        own=[s.pid for s in shell._services.values() if s.alive()],
    )
    if shell.budget.credit(seen.get('diagnosis')):
        shell.uncount()
    return text + registry_login.after(shell, seen.get('diagnosis')), seen
