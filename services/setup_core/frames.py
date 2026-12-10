"""A capture's outcome as the ONE terminal frame the setup thread renders. Stdlib only.

Here rather than in `orchestrator.setup_frames` because three processes build it: the desktop
orchestrator, the box that ran a cloud project's setup, and the cloud route that rebuilds one
from a recorded row. That module imports fastapi, which neither of the other two carries, so
the backend kept a second copy of the step translation -- and a copy is how two planes come to
render the same run differently.
"""

from __future__ import annotations


def steps(commands) -> list:
    """The commands a run made, as the thread's rows: id, state, reason."""
    out = []
    for i, c in enumerate(commands or []):
        if not isinstance(c, dict):
            continue
        if 'write' in c:
            out.append(
                {
                    'id': f'write {c["write"]}',
                    'state': 'refused' if c.get('refused') else 'ok',
                    'reason': c.get('refused') or f'{c.get("bytes", 0)} bytes',
                    'refused': bool(c.get('refused')),
                    'output': '',
                }
            )
            continue
        argv = ' '.join(c.get('argv') or [])
        if c.get('refused'):
            state, reason = 'refused', c['refused']
        elif c.get('waiting') or c.get('granted'):
            # Asked about, and never run: not refused, and not a failure either.
            state, reason = 'skipped', 'asked first, and it did not run'
        elif c.get('background'):
            state, reason = 'ok', f'started as service {c["background"]}'
        else:
            state = 'ok' if c.get('exit_code') == 0 else 'failed'
            reason = f'exit {c.get("exit_code")}'
        out.append(
            {
                'id': argv[:80] or f'command {i + 1}',
                'state': state,
                'reason': reason,
                'refused': bool(c.get('refused')),
                'output': '',
            }
        )
    return out


def asks(commands) -> list:
    """The consent questions a run left open: every command it wanted and was refused for want
    of a yes. Carried on the terminal frame, because the run ends and the question must not --
    a verified run can still have skipped the thing the person meant it to do."""
    out, seen = [], set()
    for c in commands or []:
        why = isinstance(c, dict) and (c.get('refused') or c.get('waiting'))
        if not why or c.get('verdict') != 'ask':
            continue
        name = ' '.join(c.get('argv') or [])
        if name and name not in seen:
            seen.add(name)
            out.append({'kind': 'permission', 'name': name, 'why': why})
    return out


#: A reason is a label on the page and a line in the job record, not a log.
WHY_MAX = 200


def _first(reasons: list) -> str:
    """The first reason as one bounded line with no full stop (the page adds its own), and
    how many more there were."""
    lines = [
        str(r).strip().splitlines()[0].strip().rstrip('.') for r in reasons if str(r or '').strip()
    ]
    if not lines:
        return 'a check failed'
    line = lines[0] if len(lines[0]) <= WHY_MAX else lines[0][: WHY_MAX - 1].rstrip() + '…'
    return line + (f' (+{len(lines) - 1} more)' if len(lines) > 1 else '')


def _failed(detail: dict) -> str:
    """A failed check in the person's words. A command's OUTPUT never goes into a reason --
    it is stored, and output is where a token turns up: the command and its exit code do."""
    text = str(detail.get('detail') or '')
    return text.split(':', 1)[0] if detail.get('kind') == 'cmd_exit_zero' else text


def why_not_recorded(out: dict) -> str:
    """Why this outcome was not saved, as a fragment for the person reading the page
    ("Not saved: ..."), never in the agent's words. '' for a verified one."""
    failed = [_failed(d) for d in out.get('end_details') or [] if not d.get('passed')]
    if out.get('blocked_by'):
        return out['blocked_by']
    if out.get('down_now'):
        return 'it worked earlier in this conversation, and its check fails now'
    if failed:
        # The check itself outranks what else was wrong with the answer: it is what is true
        # of the app, and the only part the person can act on.
        return "the app did not pass Varic's check: " + _first(
            [*failed, *(out.get('exited') or [])]
        )
    if out.get('problems'):
        return "setup's answer could not be checked: " + _first(out['problems'])
    if out.get('partial'):
        return out.get('why_partial') or ''
    if not out.get('verified'):
        return 'the project never reached a working state on this machine'
    return ''


def done_frame(out: dict) -> dict:
    """The agent's outcome in the shape the thread already renders, plus what is new.

    `report.steps` are the commands the agent actually ran, with the verdict each got --
    that IS the trace. `recipe` is None: the runbook is the artifact now (D6) and Record
    writes it; the replay cache (D7) is Phase 1.
    """
    return {
        'kind': 'done',
        'verified': bool(out.get('verified')),
        'partial': bool(out.get('partial')),
        'why_partial': out.get('why_partial') or '',
        'weak_check': out.get('weak_check') or '',
        'blocked_by': out.get('blocked_by') or '',
        'runbook': out.get('runbook') or '',
        'app_url': out.get('app_url') or '',
        'end_check': out.get('end_check') or [],
        'invented': out.get('invented') or [],
        'recipe': None,
        # The RAW commands, kept separate from report.steps. steps are for a human to read --
        # id, state, reason -- and dropping argv from them meant the cache the UI sent back
        # carried no command at all, so replay could never work from the button. Found by
        # driving the real routes end to end.
        'commands': [c for c in (out.get('commands') or []) if isinstance(c, dict)],
        'plan': [],
        'report': {
            'verified': bool(out.get('verified')),
            'end_passed': all(d.get('passed') for d in (out.get('end_details') or []))
            and bool(out.get('end_details')),
            'end_details': out.get('end_details') or [],
            'steps': steps(out.get('commands')),
        },
        # A conversation put every command it wanted to the person as its own card; this list
        # would be a second, dead copy of them.
        'asks': [] if out.get('asked_live') else asks(out.get('commands')),
        'rejected': list(out.get('problems') or []),
        'why_not_recorded': why_not_recorded(out),
        # Varic stopped it at a limit: what failed, what was tried, the one thing to do (R439).
        'stop_report': out.get('stop_report') or None,
        # It was verified in this conversation and is not up now: not "it's running".
        'down_now': bool(out.get('down_now')),
        # The runtimes Varic put first on the PATH, `{lang: version}` (R743): the recipe's
        # `plan.runtimes`, so the next capture prefers them.
        'runtimes': dict(out.get('runtimes') or {}),
    }
