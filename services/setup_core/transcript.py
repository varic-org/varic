"""A setup conversation as the person reads it, the same on both planes. Stdlib only.

Three processes see a conversation's events: the desktop orchestrator (in process), the box
running a cloud project's setup (it posts them on H4) and the cloud backend (it keeps them on
the project row). A frame tail drops its head and a live stream dies with its request, so what
`/setup/status/` hands a page that reloads mid-run is THIS: the conversation's entries, the
questions still open, and the state -- built by one function from one event vocabulary.

`wire` is an event as it may leave the process that made it: a judged outcome becomes the
laptop's terminal frame (`frames.done_frame`), never the raw agent answer.
"""

from __future__ import annotations

import json

from setup_core.frames import done_frame

#: The transcript is a page's history, not a log: bounded in entries and in bytes.
MAX_ENTRIES = 300
MAX_BYTES = 64 * 1024

WORKING, WAITING, DONE, PAUSED, STOPPED, IDLE = (
    'working',
    'waiting_for_you',
    'done',
    'paused',
    'stopped',
    'idle',
)

#: Entries that mean the run is doing something after it last paused for the person.
_ACTIVE = ('you', 'said', 'answered', 'step', 'secret', 'retry')

#: A status question and Varic's reply (R733): kept in the thread, but no word the run said or
#: heard -- no state, no first time, no digest reads it.
STATUS = 'status'


def _run(transcript) -> list:
    return [e for e in transcript or [] if e.get('kind') != STATUS]


def wire(ev: dict) -> dict:
    """The event as it goes on a wire: an `outcome` rides as the terminal frame it renders."""
    if 'outcome' not in ev:
        return ev
    out = {k: v for k, v in ev.items() if k != 'outcome'}
    out['frame'] = done_frame(ev['outcome']) if isinstance(ev['outcome'], dict) else None
    return out


#: What Save needs from a result. Kept on the LATEST verdict only, so a result that was not
#: saved survives a Stop or a quit and a reloaded page can still save it.
_RESULT = (
    'runbook',
    'end_check',
    'invented',
    'commands',
    'why_partial',
    'weak_check',
    'stop_report',
)

#: Why a run ended when the app was closed under it (boot recovery writes it).
APP_CLOSED = 'The app was closed during setup.'


def _verdict(frame: dict) -> dict:
    return {
        'kind': 'verdict',
        'verified': bool(frame.get('verified')),
        'partial': bool(frame.get('partial')),
        'blocked_by': frame.get('blocked_by') or '',
        'why_not_recorded': frame.get('why_not_recorded') or '',
        'app_url': frame.get('app_url') or '',
        **({'down_now': True} if frame.get('down_now') else {}),
        **{k: frame[k] for k in _RESULT if frame.get(k)},
        **({'invented': frame['invented']} if isinstance(frame.get('invented'), list) else {}),
    }


def entries(ev: dict) -> list:
    """What one (wired) event adds to the transcript. Most events add nothing."""
    name = ev.get('event')
    if name == 'you_said':
        return [{'kind': 'you', 'text': str(ev.get('text') or '')}]
    if name == 'said':
        return [{'kind': 'said', 'text': str(ev.get('text') or '')}]
    if name == 'status_exchange':
        return [
            {'kind': STATUS, 'asked': str(ev.get('asked') or ''), 'text': str(ev.get('text') or '')}
        ]
    if name == 'needs_you' and isinstance(ev.get('ask'), dict) and ev['ask'].get('id'):
        return [{'kind': 'ask', 'ask': dict(ev['ask'])}]
    if name == 'answered':
        return [{'kind': 'answered', 'id': str(ev.get('id') or ''), 'value': ev.get('value')}]
    if name == 'auto_allowed':
        # Auto ran it without asking: the row says so after a reload too (R439).
        return [{'kind': 'auto', 'name': str(ev.get('name') or ''), 'key': ev.get('key') or ''}]
    if name == 'ask_closed':
        return [{'kind': 'ask_closed', 'id': str(ev.get('id') or ''), 'why': ev.get('why') or ''}]
    if name == 'secret_saved':
        # By NAME: the value never leaves the process that was handed it.
        return [{'kind': 'secret', 'name': str(ev.get('name') or '')}]
    if name == 'step_finished':
        step = {'kind': 'step', 'id': str(ev.get('id') or ''), 'state': ev.get('state') or ''}
        if isinstance(ev.get('diagnosis'), dict):
            step['why'] = str(ev['diagnosis'].get('message') or '')
        return [{**step, **({'exit_code': ev['exit_code']} if 'exit_code' in ev else {})}]
    if name == 'fix_applied':
        return [
            {'kind': 'retry', 'attempt': ev.get('attempt') or 0, 'action': ev.get('action') or ''}
        ]
    if name == 'step_refused':
        step = {'kind': 'step', 'id': str(ev.get('id') or ''), 'state': 'refused'}
        return [{**step, 'why': str(ev.get('why') or '')}]
    if name in ('done', 'waiting'):
        frame = ev.get('frame')
        verdict = [_verdict(frame)] if isinstance(frame, dict) else []
        return [*verdict, {'kind': 'state', 'state': DONE if name == 'done' else WAITING}]
    if name == 'paused':
        return [{'kind': 'state', 'state': PAUSED}]
    if name == 'stopped':
        return [{'kind': 'state', 'state': STOPPED}]
    return []


def add(transcript: list, ev: dict) -> bool:
    """Append what `ev` adds, in place, trimmed to the bounds. True when anything was added."""
    new = entries(ev)
    if not new:
        return False
    if any(e['kind'] == 'verdict' for e in new):
        for e in transcript:
            if e.get('kind') == 'verdict':
                for k in _RESULT:
                    e.pop(k, None)
    transcript.extend(new)
    del transcript[: max(0, len(transcript) - MAX_ENTRIES)]
    while len(transcript) > 1 and len(json.dumps(transcript, default=str)) > MAX_BYTES:
        del transcript[0]
    return True


def pending(transcript) -> list:
    """The questions still open: asked, not answered, not withdrawn, not ended by a Stop, and
    not before a finished result. A pause keeps them: its answer starts the next run."""
    open_: dict = {}
    for e in transcript or []:
        if e.get('kind') == 'ask':
            open_[e['ask']['id']] = e['ask']
        elif e.get('kind') in ('answered', 'ask_closed'):
            open_.pop(e.get('id'), None)
        elif e.get('kind') == 'state' and e.get('state') == STOPPED:
            open_.clear()
        elif e.get('kind') == 'verdict' and (e.get('verified') or e.get('partial')):
            # It finished: an older box left what it asked on the way open over the result.
            open_.clear()
    return list(open_.values())


def state(transcript, running: bool) -> str:
    """Where the conversation stands. A run that is not live can only be paused, stopped or
    idle: whatever it last said about working or waiting died with it."""
    transcript = _run(transcript)
    last = IDLE
    for e in reversed(transcript or []):
        if e.get('kind') == 'state':
            last = e['state']
            break
        if e.get('kind') in _ACTIVE:
            last = WORKING
            break
    if last == WAITING and not pending(transcript):
        # Waiting with no question open: an older box's word for a turn that asked nothing.
        last = DONE
    if running:
        return last if last in (WORKING, WAITING, DONE) else WORKING
    return last if last in (PAUSED, STOPPED) else (IDLE if not transcript else STOPPED)


def closed(transcript: list) -> None:
    """The app closed under this run: it ended stopped, and the thread says why."""
    transcript.append({'kind': 'state', 'state': STOPPED, 'why': APP_CLOSED})


def blocked_by(transcript) -> str:
    """The wall the last verdict named, '' when it named none or there is no verdict yet."""
    for e in reversed(transcript or []):
        if e.get('kind') == 'verdict':
            return e.get('blocked_by') or ''
    return ''


def ask_of(transcript, ask_id: str) -> dict | None:
    """The ask with this id, as the transcript recorded it, or None."""
    return next(
        (
            e['ask']
            for e in transcript or []
            if e.get('kind') == 'ask' and e['ask'].get('id') == ask_id
        ),
        None,
    )


def answer_message(transcript, ask_id: str, value) -> str:
    """An answer to a question whose run has gone, as the message that starts the next one."""
    ask = ask_of(transcript, ask_id)
    if ask is None:
        return f'Answer: {value}'
    if ask.get('kind') == 'secret':
        return secret_message(ask.get('name', ''), value)
    if ask.get('kind') == 'permission':
        return f'The answer to `{ask.get("name", "")}` was {value!s}.'
    return f'Your question "{ask.get("question", "")}" was answered: {value}'


#: What a secret ask's answer says when the card saved the value straight to the project.
SAVED = 'saved'

#: A secret card answered with one of these gave nothing: said as skipped, on both planes.
DECLINED = frozenset({'', 'no', 'skip', 'skipped', 'none', 'false'})


def secret_message(name: str, value) -> str:
    """A secret ask's answer as the agent reads it: whether it was saved, never the value."""
    if value == SAVED:
        return (
            f'`{name}` is saved as a project secret. It is in the environment of every '
            'command from now on; refer to it by name and never write its value into a file.'
        )
    return f'`{name}` was not given. Carry on without it, or say what it blocks.'


def view(transcript, running: bool) -> dict:
    """The conversation half of `/setup/status/`, identical on both planes."""
    return {
        'transcript': list(transcript or []),
        'pending_asks': pending(transcript),
        'state': state(transcript, running),
    }


def digest(transcript) -> str:
    """What happened before, for the agent of the next run of this conversation: the person's
    words, their answers, the secrets saved (by name), what setup told them, and the last
    verdict. Built from the transcript, which every ending keeps -- a Stop and a crash too."""
    said, answers, secrets, told, verdict = [], [], [], [], None
    asks = {}
    for e in transcript or []:
        kind = e.get('kind')
        if kind == 'you':
            said.append(e.get('text') or '')
        elif kind == 'ask':
            asks[e['ask'].get('id')] = e['ask']
        elif kind == 'answered':
            ask = asks.get(e.get('id')) or {}
            question = ask.get('question') or ask.get('name') or 'a question'
            answers.append(f'{question} -> {e.get("value")}')
        elif kind == 'secret' and e.get('name') not in secrets:
            secrets.append(e.get('name'))
        elif kind == 'said':
            told.append(e.get('text') or '')
        elif kind == 'verdict':
            verdict = e
    parts = []
    if said:
        parts.append('You were told:\n' + '\n'.join(f'- {s}' for s in said))
    if answers:
        parts.append('Answers you got:\n' + '\n'.join(f'- {a}' for a in answers))
    if secrets:
        parts.append(
            'Saved as project secrets, in the environment of every command (use them by name): '
            + ', '.join(secrets)
        )
    if told:
        parts.append('You told them:\n' + '\n'.join(f'- {t[:500]}' for t in told[-8:]))
    if verdict is not None:
        state = 'verified' if verdict.get('verified') else 'not verified'
        why = verdict.get('blocked_by') or verdict.get('why_not_recorded') or ''
        url = verdict.get('app_url') or ''
        parts.append(
            f'Last verdict: {state}{f" ({why})" if why else ""}{f" at {url}" if url else ""}.'
        )
    return '\n\n'.join(parts)


def join(items: list) -> dict:
    """The first message of a run from what leads it, in order: messages said while the last
    run's Stop landed, then the one that starts it. `{note, echo, secrets, kept}` -- `echo`
    when any of it is the person's own words, so the thread shows them as said."""
    return {
        'note': '\n\n'.join(str(i.get('text') or '') for i in items if i.get('text')),
        'echo': any(i.get('echo') for i in items),
        'secrets': [n for i in items for n in i.get('secrets') or []],
        'kept': [n for i in items for n in i.get('kept') or []],
    }


def queued_view(items) -> list:
    """What `/setup/status/` shows waiting to open the next run: the person's words only."""
    return [str(i.get('text') or '') for i in items or [] if i.get('echo')]


def first_time(*, history, running: bool, ran: bool, mode: str) -> tuple[bool, str]:
    """`(first_time, mode)`: the one moment the page offers "Try it yourself" or "I'll tell you
    how" -- nothing said, never run, nothing chosen -- and that choice, until a run starts."""
    started = bool(_run(history) or running or ran)
    mode = '' if started else (mode or '')
    return not (started or mode), mode
