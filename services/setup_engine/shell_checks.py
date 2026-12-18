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
from setup_engine import container, registry_login, split_code
from setup_engine.budget import _probing as probing

#: Programs that run a FILE they are handed as their program. A file this run wrote itself is
#: a program varic never read, exactly like the string after `node -e`, so it asks the same.
INTERPRETERS = frozenset(
    'node nodejs deno bun tsx ts-node python python2 python3 ruby perl php sh bash zsh dash'.split()
    + 'ksh fish osascript lua Rscript julia swift elixir expect tclsh'.split()
)


#: Names that only move where a command keeps its files: set for one command they change no
#: program, so their card recommends yes (2026-12-10: pip filled the cage's 1 GB `/tmp` and the
#: agent's `env TMPDIR=<project>/.tmp pip install` was refused, ending setup "blocked").
WHERE_FILES_GO = frozenset({'TMPDIR', 'HOME'})


def _split_env(argv: list) -> tuple[list, list]:
    """`(names, command)` of an `env [-flags] NAME=value ... cmd`; ([], argv) when not one."""
    if os.path.basename(argv[0]) != 'env':
        return [], argv
    names = []
    for i, t in enumerate(argv[1:], 1):
        if t.startswith('-') and not names:
            continue
        name, eq, _ = t.partition('=')
        if not eq:
            return names, argv[i:]
        names.append(name)
    return names, []


def env_names(argv: list) -> list:
    """The names an `env NAME=value ... cmd` prefix sets, [] when it is not one."""
    return _split_env(argv)[0]


def unsafe_env(argv: list) -> str:
    """Why an `env NAME=value ...` prefix needs the person, or ''. A name like NODE_OPTIONS or
    LD_PRELOAD changes WHAT runs, so it is a program varic has not read."""
    for name in env_names(argv):
        if not name.replace('_', 'a').isalnum() or name[0].isdigit():
            return f'`{name}` is not an environment variable name'
        if unsafe_name(name):
            return f'`{name}` changes how this command runs; it is set for this one command only'
    return ''


def env_question(argv: list) -> tuple[str, str]:
    """`(card, recommended)` for an env prefix: what is set, for one command, nothing saved."""
    names, command = _split_env(argv)
    rest = ' '.join(command)
    sets = ', '.join(f'`{n}`' for n in names if unsafe_name(n))
    card = f'Run `{rest[:60]}` with {sets} changed for this one command? Nothing is saved.'
    safe = all(n in WHERE_FILES_GO or not unsafe_name(n) for n in names)
    return card, 'yes' if safe else 'no'


def gate(shell, argv: list, verdict: str, reason: str, stop: str, ask: str) -> tuple[str, str]:
    """A write outside the project is refused; an env prefix that changes how a command runs
    is asked about every time, never refused unasked. Auto asks only when the card would
    recommend no (`LD_PRELOAD`): a temp folder or HOME for one command runs, logged as
    auto-allowed (`Inbox.consent`). A runtime switch the classifier stopped
    (`GOTOOLCHAIN=auto`) keeps its own reason."""
    outside = outside_write(shell, argv) if verdict == ask else ''
    if outside:
        return stop, outside
    why = unsafe_env(argv) if verdict != stop else ''
    if not why:
        return verdict, reason
    if why.endswith('not an environment variable name'):
        return stop, why
    inbox, question = shell._inbox, env_question(argv)
    if inbox is not None and not (inbox.auto and question[1] == 'yes'):
        inbox.sticky[' '.join(argv)] = question
    return ask, why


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


def malformed(shell, argv: list) -> str:
    """Why this argv is not even a command to judge, or ''. Code split across items is not
    the step failing, so its shell call is given back (`split_code`)."""
    if not argv:
        return 'run needs argv, a non-empty list'
    said = split_code.before(argv)
    if said:
        shell.uncount(total=False)
    return said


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


def capped(shell) -> str:
    """Which of the shell's call limits is spent, said for the agent, or ''. A spent one is a
    stop like the budget's own, so Varic's stop report says it and what to do next."""
    kind, said = (
        ('session', f'has used all {shell.session_cap} shell calls it allows')
        if shell._total >= shell.session_cap
        else ('calls', f'has had {shell.call_cap} failed shell calls')
        if shell._calls >= shell.call_cap
        else ('', '')
    )
    if kind and shell.budget is not None:
        shell.budget.cap(kind, said)
    return said


def after(shell, argv: list, result: dict, cwd: str = '') -> tuple[str, dict]:
    """`(text for the agent, fields for the step row)` once a foreground command ran."""
    if waits(argv) and result.get('exit_code') != 0:
        # A failed poll (a curl before the server is up) is not a failure of the message's
        # (`call` gives a clean one back already). The conversation's own limit still counts
        # it, and a `sleep` still runs the clock.
        shell.uncount(total=False)
    hint = split_code.after(argv, result.get('output') or '') if result.get('exit_code') else ''
    if shell.budget is None:
        return hint, {}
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
    return text + hint + registry_login.after(shell, seen.get('diagnosis')), seen


_RUN_LESS = (
    'Run less at once: stop services this check does not need, one worker (`--concurrency=1`), '
    'one build at a time.'
)


def out_of_memory(machine, code, argv=()) -> str:
    """What exit 137 (killed, almost always for memory) means and what comes next, for the
    agent to act on and to say to the person in plain words -- never a bare "blocked"."""
    if getattr(machine, 'memory', ()):
        return _vm_out_of_memory(machine, code, argv)
    if code not in (137, -9):  # -9: a native process's SIGKILL, as Python reports it
        return ''
    rt = getattr(machine, 'runtime', None)
    total = getattr(rt, 'mem_total_mb', 0) or 0
    if rt is None:
        where, fix = 'this computer', 'close other apps or give this computer more memory'
    elif total:
        where = f'this box ({total} MB; setup may use {container.memory_limit(total)} MB)'
        fix = f'move the project to a box with more than {total} MB of memory'
    else:
        where, fix = 'this box', 'give this box more memory'
    return (
        f'\n\nVARIC: exit 137 = killed, almost always out of memory on {where}. Do not retry '
        f'it as it was. {_RUN_LESS} If it still dies, end with `blocked_by` '
        f'saying: "This project needs more memory than {where} has. Next: {fix}, then run '
        'setup again."'
    )


def _vm_out_of_memory(machine, code, argv) -> str:
    """In a setup VM: a command killed (137), or a container Docker killed for memory, which a
    `docker compose up -d` that exited 0 never shows. Varic's sentence for the person, in
    plain numbers, is fixed here; the verdict puts it in place of the agent's (`verdict`)."""
    killed = ['the command'] if code in (137, -9) else []
    if code not in (0, None) or any('docker' in str(a) for a in argv):
        try:
            new = [n for n in machine.oom_killed() if n not in machine.oom_seen]
        except Exception:  # noqa: BLE001 -- a check that cannot run says nothing
            new = []
        machine.oom_seen.update(new)
        named = [f'`{n}`' for n in new if not n.startswith('#')]
        killed += named or (['a process'] if new and not killed else [])
    if not killed:
        return ''
    from setup_engine.vm_size import short_of_memory

    machine.oom = True
    limit, most, kind = machine.memory
    return (
        f'\n\nVARIC: out of memory: {", ".join(killed)} was killed at the {limit} GB this setup '
        f'has (this worker gives at most {most} GB). Do not retry it as it was. {_RUN_LESS} '
        'If it still runs out, end with exactly this `blocked_by`, and ask nothing else about '
        f'memory: "{short_of_memory(limit, most, kind)}"'
    )
