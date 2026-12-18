"""Varic's side of one setup answer: the outcome it records, and what it tells the agent when the
answer cannot stand. Split from `conversation.py` at the 500-line wall.
"""

from __future__ import annotations

import os
import re

from setup_core.ask_copy import grant_key
from setup_core.classify import unwrap
from setup_core.classify_rules import RUN_EXACT, SHELLISH, VERSION_FLAGS
from setup_core.container_argv import parse
from setup_engine import agent as setup_agent
from setup_engine import cage as setup_cage
from setup_engine import deploy_turn, frontends, runtime_audit
from setup_engine.budget import _probing, _step
from setup_engine.local_key import is_local_key
from setup_engine.make_login import RUNBOOK_LINE
from setup_engine.vm_size import short_of_memory

#: The turn after the person said to finish (`prose.wants_finish`) ended without a result.
FINISH_NUDGE = (
    'You were told to finish. Your shell is withdrawn. Reply now with the runbook, then '
    'the setup-result block, using the check they named if they named one.'
)


#: The check passes, on a result written before what the agent did since (`turns.again`).
RUNBOOK_NOW = (
    'Varic ran your end check again and it passes now, but the runbook you gave was written '
    'before what you did since. Reply with the runbook as it now stands, then the '
    'setup-result block.'
)
STALE = (
    'It starts, but the runbook was written before the last fix and was never checked as it '
    'now stands.'
)


#: A `blocked_by` nothing forced: sent back once (`turns`), accepted if it stands.
CHALLENGE = (
    'You answered `blocked_by`, but nothing in this run was refused and no credential is '
    'outstanding. `blocked_by` is only for what needs them even after a yes: a credential only '
    'they have, a change to tracked code, something they said no to. A port or a name held by '
    "another container or process is not one: move THIS project's port, or run the command "
    "that stops this project's own leftover container (Varic asks them). Never stop or remove "
    "a container that is not this project's. If you can go on, do it now and answer with the "
    'result; if it truly stands, answer with the same `blocked_by`.'
    '\n\nReply with the runbook, then the setup-result block.'
)


def unforced(conv) -> bool:
    """Nothing the person did stands behind a `blocked_by`: no command refused, no question
    answered no or skipped, no secret declined or still asked for."""
    inbox = conv.inbox
    return not (
        inbox.refused
        or inbox.refused_keys
        or any(e.get('declined') for e in inbox.transcript)
        or any(a['kind'] == 'secret' for a in inbox.pending())
        or any(c.get('refused') for c in conv.shell.log[conv.shell.mark :])
    )


def stale(out: dict) -> dict:
    """A passing check over a runbook nobody rewrote after the fix: partial, never verified."""
    return {**out, 'verified': False, 'partial': True, 'why_partial': STALE}


def _bullets(lines) -> str:
    return '\n'.join(f'- {line}' for line in lines)


def complaint(judged: dict, last: bool = False) -> str:
    """What the agent is sent back: the end check's own failure first, whatever else was wrong
    with the answer. `last`: no correction turn follows this one."""
    failed = [d['detail'] for d in judged.get('end_details') or [] if not d['passed']]
    exited = judged.get('exited') or []
    parts = []
    if failed:
        parts.append('Varic evaluated your end check and it FAILED:\n' + _bullets(failed))
    if exited:
        parts.append('Services you started have exited:\n' + _bullets(exited))
    if judged['problems']:
        parts.append('Your answer could not be used:\n' + _bullets(judged['problems']))
    if failed or exited:
        parts.append(
            'The app is not working yet, and the page tells them "Not saved: " with this '
            'reason. Request the app URL yourself (curl it), read the status of every service '
            'and container and the log of any that exited or errors, and fix what it names: a '
            'missing non-secret variable goes in `.env`, a credential is asked for with '
            '`ask_user` kind "secret". Before blaming the code, rule out what setup itself '
            'did: stale builds, dev and production mixed, an old server on the port. Rebuild '
            'clean and run one way; if that fixes it, say setup broke it. Then check again '
            'before you answer.'
        )
    else:
        parts.append(
            'Finish the setup, ask with ask_user if you need a decision '
            'only they can make, or say so with `blocked_by`.'
        )
    if last:
        parts.append(
            'This is the last correction Varic sends for this message: if it still cannot '
            'pass, answer with `blocked_by` naming exactly what stops it.'
        )
    return '\n\n'.join(parts) + '\n\nReply with the runbook, then the setup-result block.'


def never_ran(log) -> list:
    """The container and database commands in `log` that were asked about and never ran --
    refused, or still waiting on a yes -- with no later spelling of the same kind that did. What
    they start is not up, whatever the end check found (R439 §6)."""
    refused: dict = {}
    ran: set = set()
    for c in log or []:
        argv = c.get('argv') if isinstance(c, dict) else None
        if not argv:
            continue
        key = grant_key(argv)
        if key != 'containers' and not key.startswith('db-local:'):
            continue
        if (c.get('refused') or c.get('waiting') or c.get('granted')) and (
            c.get('verdict') == 'ask'
        ):
            refused.setdefault(key, ' '.join(argv))
        elif c.get('background') or c.get('exit_code') == 0:
            ran.add(key)
    return [cmd for key, cmd in refused.items() if key not in ran]


def exited(shell) -> list:
    """Background services this run started that died with an error: a backend killed while
    the frontend answers is part of the app (R439 §6). A dead one is passed over only when
    the same command, in the same folder, was started after it had died and is alive."""
    entry = {e['pid']: e for e in shell.log if e.get('background')}
    live = [entry[s.pid] for s in shell._services.values() if s.alive() and s.pid in entry]

    def restarted(pid) -> bool:
        was = entry.get(pid)
        return bool(was) and any(
            e['argv'] == was['argv']
            and e.get('cwd') == was.get('cwd')
            and pid in e.get('after', ())
            for e in live
        )

    return [
        f'`{" ".join(entry[s.pid]["argv"]) if s.pid in entry else name}` exited '
        f'(code {s.exit_code()})'
        for name, s in shell._services.items()
        if not s.alive() and s.exit_code() not in (0, None) and not restarted(s.pid)
    ]


#: Container verbs that bring up what is already defined (`run` and `create` do not).
_UP = frozenset({'up', 'start', 'restart'})


def _up(entry: dict) -> tuple | None:
    """`(tokens, read)` for a container command in the log that ran and brings things up."""
    if entry.get('exit_code') != 0:
        return None
    inners = unwrap(entry['argv'])[1]
    tokens = inners[0] if len(inners) == 1 else entry['argv']
    read = parse(tokens)
    return (tokens, read) if read and read['verb'] in _UP else None


def _whole_stack(entry: dict) -> bool:
    """A detached start of this project's whole compose stack: no other project named, no
    single service picked out."""
    tokens, read = _up(entry) or ([], None)
    if not read or not read['compose']:
        return False
    if any(flag in ('-p', '--project-name') for flag, _value in read['globals']):
        return False
    return all(t.startswith('-') for t in tokens[tokens.index(read['verb']) + 1 :])


def started(log) -> bool:
    """Something in `log` was started: the only reason to wait for an app to come up."""
    return any(e.get('background') or _up(e) for e in log if e.get('argv'))


#: Container verbs that only report.
_REPORTS = frozenset({'ps', 'logs', 'config', 'images', 'inspect', 'info', 'version', 'top'})


def _looks(argv: list) -> bool:
    """A command that only looks: the classifier's read-only set (`RUN_EXACT`), a version
    probe, a probe of what setup started (`budget._probing`), a container report."""
    inners = unwrap(argv)[1]
    tokens = [str(a) for a in (inners[0] if len(inners) == 1 else argv)]
    program, sub = os.path.basename(tokens[0]), next(iter(tokens[1:]), None)
    if (program, None) in RUN_EXACT or (program, sub) in RUN_EXACT or _probing(tokens):
        return True
    read = parse(tokens)
    return bool(read and read['verb'] in _REPORTS) or (len(tokens) == 2 and sub in VERSION_FLAGS)


def acted(shell, since: int) -> bool:
    """The agent changed something from `since` in the log on: wrote a file, started or
    stopped a service, or ran a command that can change state. Looking is never acting."""
    if any(at >= since for at, _name in shell.stopped):
        return True
    return any(
        ('write' in e and not e.get('refused'))
        or (('exit_code' in e or e.get('background')) and not _looks(e['argv']))
        for e in shell.log[since:]
    )


def _unreadable(entry: dict) -> bool:
    """A command that ran and hands its work to a shell, an interpreter or a Makefile: what
    it started cannot be read from its argv."""
    program = os.path.basename(str(entry['argv'][0]))
    return entry.get('exit_code') == 0 and (program in SHELLISH or program == 'make')


def stopped_own(shell) -> list:
    """Services the agent stopped itself in this message and left stopped. One it started again
    after -- as a service, under that name or with that command; or, for containers, by a
    detached start of the whole stack -- is not what failed the check; nor is one followed by
    a wrapper Varic cannot read (`sh -c`, `make up`), which may have started it. A hint to the
    agent beside the check's own failure, so it errs toward not blaming."""
    left = []
    for at, name in shell.stopped:
        if at < shell.mark:
            continue
        was = next((e for e in reversed(shell.log[:at]) if e.get('background') == name), {})
        step = _step(was['argv']) if was else None
        compose = bool(was and parse(was['argv']))
        again = (
            (e['background'] == name or _step(e['argv']) == step)
            if e.get('background')
            else _unreadable(e) or (compose and _whole_stack(e))
            for e in shell.log[at:]
            if e.get('argv')
        )
        if not any(again):
            left.append(name)
    return left


def _why_partial(invented: list, missing: list, checked: list, down: list = ()) -> str:
    why = list(checked) + list(down)
    if missing:
        names = ', '.join(f'`{m}`' for m in missing)
        why.append(f"{names} never ran, so what it starts isn't running")
    if invented:
        names = ', '.join(str(i.get('name', '?')) for i in invented)
        why.append(f'{names} had to be made up, so nothing that depends on it was tested')
    return 'It starts, but ' + '; and '.join(why) + '.'


_MEMORY = re.compile(r'memory|\boom|\bram\b|\b137\b', re.IGNORECASE)


def ran_out(machine, blocked: str) -> str:
    """A setup VM that ran out of memory and a stop about memory: the person hears Varic's
    numbers, never the agent's words about a VM (`shell_checks.out_of_memory`)."""
    if blocked and getattr(machine, 'oom', False) is True and _MEMORY.search(blocked):
        return short_of_memory(*machine.memory)
    return blocked


def _stop_report(conv, res, blocked: str) -> dict:
    got = deploy_turn.from_result(conv, res, blocked)
    machine = conv.shell.machine
    if getattr(machine, 'oom', False) is True and blocked == short_of_memory(*machine.memory):
        # Varic's memory sentence: the agent's question and options about it go too.
        got = {**got, 'failed': blocked, 'cause': blocked, 'question': '', 'options': [],
               'you_do': blocked}  # fmt: skip
    return got


def outcome(res, runbook, problems, text, end_passed, details, conv, now) -> dict:
    blocked = str(res.get('blocked_by') or '').strip()
    # Before anything that works can be saved: did it run on a runtime setup installed itself?
    own = (
        runtime_audit.audit(conv.shell.machine, conv.shell.log, conv.shell.had)
        if (end_passed and not blocked)
        else ''
    )
    blocked = own or ran_out(conv.shell.machine, blocked)
    # A value the model made up cannot be evidence that the project works (R384).
    invented = setup_agent._normalise_invented(res.get('invented'))
    # A framework's own local signing key is a real key for this install, whoever made it:
    # it reaches no outside service, so it does not make a passing run partial.
    invented = [i for i in invented if not is_local_key(i.get('name'))]
    # Derived from what ran, not from what the agent says: a frontend up over a backend whose
    # containers never started is part of the app.
    missing = never_ran(conv.shell.log[conv.shell.mark :])
    # A check that passed on less than it asked for (`login_ok` on a JS login, a box).
    checked = [d['partial'] for d in details or [] if d.get('partial')]
    down = exited(conv.shell)
    if end_passed and not blocked:  # every frontend the repo declares, loaded (R866)
        problems = [
            *problems,
            *frontends.unchecked(frontends.root_of(conv.shell), res.get('end_check')),
        ]
    left = [] if end_passed else stopped_own(conv.shell)
    if left:
        names = ', '.join(f'`{n}`' for n in left)
        problems = [
            *problems,
            f"stopped {names} before Varic's end check ran and never started it again. Varic "
            'checks the app left running: start it and leave it up.',
        ]
    partial = bool(
        end_passed and not problems and not own and (invented or missing or checked or down)
    )
    return {
        'where': setup_cage.summary(conv.machine),
        'where_note': setup_cage.describe(conv.machine),
        'verified': bool(end_passed and not problems and not partial and not blocked),
        'partial': partial,
        'blocked_by': blocked,
        'own_runtime': bool(own),
        'weak_check': setup_agent.weak_check(res.get('end_check') or []),
        'invented': invented,
        'why_partial': (
            _why_partial(invented, missing, checked, down) + deploy_turn.partial_tail(conv)
        )
        if partial
        else '',
        'stop_report': _stop_report(conv, res, blocked) if blocked else None,
        'runbook': untemp(
            f'{runbook}\n\n{RUNBOOK_LINE}'
            if conv.test_login.made and runbook and 'SETUP_TEST_USER' not in runbook
            else runbook
        ),
        # Every command it wanted was put to the person as its own card, answered or still
        # open; the terminal frame's "refused, ask again" list would be a second, dead copy.
        'asked_live': True,
        'end_check': res.get('end_check') or [],
        'app_url': app_url(res.get('app_url')),
        'end_details': details,
        'exited': down,
        'problems': problems,
        'commands': conv.shell.recorded(),
        'services': sorted(conv.shell._services),
        'seconds': round(now - conv._started, 1),
        'model': conv.model,
        'raw': text,
    }


#: The throwaway copy setup ran in (`agent._Workspace`), however it is written: never a place
#: a teammate's runbook can `cd` to.
_WORKSPACE = re.compile(r'(?:[~\w./-]*/)?varic-setup-[a-z0-9_]{8}(?![\w-])')
REPO_ROOT = '<repo-root>'


def untemp(runbook: str) -> str:
    """The runbook with setup's temp copy of the repository named as the repository root."""
    return _WORKSPACE.sub(REPO_ROOT, runbook or '')


def app_url(value) -> str:
    """The URL the app answers on, or '' -- a model with no server to name writes "none"."""
    url = value.strip() if isinstance(value, str) else ''
    return url if re.match(r'https?://\S+$', url) else ''


def recheck(conv) -> dict:
    """A message after a verified result that brought no new one: is it still up? Its end
    check again, with no wait. Down now, "it's running" would be a lie (R439 §6)."""
    out = conv.outcome
    passed, details = setup_agent._judge(
        {'end_check': out.get('end_check') or []},
        [],
        conv.shell.root,
        conv._emit,
        conv.machine,
        wait_s=0,
        env=getattr(conv.shell.machine, 'env', None),
    )
    if passed:
        return out
    return {**out, 'verified': False, 'down_now': True, 'end_details': details}


def stopped(conv, report: dict, now) -> dict:
    """The outcome of a message Varic stopped at a limit (`budget`): the agent's own result if it
    still came up, else its answer with Varic's stop report -- what failed, what was tried, the
    one thing the person must do -- which no agent wording replaces."""
    out = conv.outcome or {}
    if out.get('verified') or out.get('partial'):
        return out
    if not out:
        out = outcome({}, '', [], '', False, [], conv, now)
    return {
        **out,
        'verified': False,
        'stop_report': deploy_turn.enrich(conv, report),
        'blocked_by': out.get('blocked_by') or f'{report["why"]} {report["you_do"]}',
    }
