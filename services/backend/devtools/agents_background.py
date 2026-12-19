from __future__ import annotations

import logging

from . import agents_inbox, agents_inbox_keys, execution, host_work
from .models import AgentTurn, HostWork

log = logging.getLogger('varic.devtools')

DEFAULT_MIN, MAX_MIN = 60, 360
State = HostWork.State


def _mine(turn):
    return HostWork.objects.filter(kind=HostWork.Kind.AGENTS,
                                   params__agent_id=turn.agent_id, params__has_key='background',
                                   state__in=(State.QUEUED, State.RUNNING))  # fmt: skip


def tool(turn: AgentTurn, name, args) -> str:
    action = str(args.get('action') or 'start')
    if action == 'list':
        rows = [f'{w.id}: {w.state}, since {w.created_at.isoformat(timespec="minutes")}: '
                f'{w.params["background"]["command"][:200]}' for w in _mine(turn).order_by('id')]  # fmt: skip
        return '\n'.join(rows) or 'No background commands running.'
    if action == 'stop':
        work = _mine(turn).filter(pk=args['id'] if type(args.get('id')) is int else None).first()
        if work is None:
            raise ValueError('None of your running commands has that id: list them first.')
        if work.state == State.QUEUED:
            host_work.finish(work, state=State.FAILED, reason='Stopped.', error_kind='stopped')
        else:
            HostWork.objects.filter(pk=work.pk).update(cancel_requested=True)
        return f'Stopping background command {work.id}; you get its last output as a new message.'
    if action != 'start':
        raise ValueError('action is start, list or stop.')
    command = str(args.get('command') or '').strip()
    if not command:
        raise ValueError('Give the command to run.')
    minutes = args.get('timeout_minutes') or DEFAULT_MIN
    if type(minutes) is not int or not 1 <= minutes <= MAX_MIN:
        raise ValueError(f'timeout_minutes is 1 to {MAX_MIN}.')
    job = {
        'command': command,
        'note': str(args.get('note') or '')[:2000],
        'timeout_s': minutes * 60,
    }
    work = execution.enqueue(execution.of_agent(turn.agent), kind=HostWork.Kind.AGENTS,
                             params={'turn_id': turn.id, 'agent_id': turn.agent_id, 'background': job})  # fmt: skip
    return (
        f'Started background command {work.id} (stops after {minutes} min). When it ends you '
        'get a new message in this chat with its output: finish this answer now.'
    )


def on_result(work: HostWork, payload) -> None:
    detail, job = dict(payload.detail or {}), work.params['background']
    host_work.finish(work, state=State.DONE if payload.ok else State.FAILED,
                     reason='' if payload.ok else str(payload.error or ''),
                     error_kind=payload.error_kind, result={'exit': detail.get('exit')})  # fmt: skip
    if payload.ok:
        said = (f'{detail.get("ended", "finished")} with exit code {detail.get("exit")}.\n\nIts last '
                f'output:\n```\n{detail.get("output") or "(none)"}\n```')  # fmt: skip
    else:
        said = f'could not run: {payload.error}'
    _follow_up(work, job, said)


def on_lost(work: HostWork) -> None:
    host_work.finish(
        work, state=State.FAILED, reason='The worker went away.', error_kind='host_lost'
    )
    _follow_up(work, work.params['background'], 'was lost: the worker running it went away.')


def _follow_up(work, job, said) -> None:
    turn = (
        AgentTurn.objects.select_related('agent__project').filter(pk=work.params['turn_id']).first()
    )
    if turn is None:
        return
    note = f'\n\nYour note when you started it: {job["note"]}' if job.get('note') else ''
    prompt = f'Your background command {work.id} (`{job["command"]}`) {said}{note}'
    try:
        agents_inbox.post(agents_inbox.Source.COMMAND, key=agents_inbox_keys.of(work.pk),
                          agent=turn.agent, session=turn.session, text=prompt,
                          origin='Background command', reply_to=turn.reply_to or None,
                          payload={'quiet': True} if turn.quiet else None)  # fmt: skip
    except ValueError as exc:
        log.warning('background command %s: no follow-up: %s', work.id, exc)
