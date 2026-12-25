from __future__ import annotations

import difflib
import hashlib
import json
import logging
import re
from datetime import datetime, timedelta

import requests
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from agents_core import events, routing
from agents_core import triggers as shared

from . import agents_github, agents_triggers
from .models import AgentTrigger, AgentTurn, HostWork

log = logging.getLogger('varic.devtools')

MINUTES = {'m': 1, 'h': 60, 'd': 24 * 60}
SPAN = r'(\d+)\s*(m|mins?|minutes?|h|hrs?|hours?|d|days?)'
IN, EVERY = re.compile(rf'in\s+{SPAN}', re.I), re.compile(rf'every\s+{SPAN}', re.I)
DAILY = re.compile(r'(every day|daily|weekdays)\s+at\s+(\d{1,2}:\d{2})', re.I)
MAX_AHEAD = timedelta(days=30)
MAX_JOBS = 10
MAX_NOTE, MAX_NOTES = 16 * 1024, 64 * 1024
MAX_OUTPUT, MAX_DIFF, MAX_URL = 8000, 4000, 256 * 1024
FAILS = 3
NOTE = ('This run comes from scheduled job {id}. It is a fresh session: this message and your memory hold all it '
        'knows. Your final answer is delivered for you: reported to the chat that set the job{where}. '
        'So make your answer the message itself (the reminder, the report), never a note about posting '
        'it, and do not post it with slack_post. If nothing new needs saying, answer exactly NOTHING. '
        'Keep what the next run needs with schedule_run action note. {end}')  # fmt: skip
ONCE = 'This job runs once and then ends by itself.'
REPEATS = (
    'When the job has done its work, or what it waits for can no longer happen (merged, '
    'closed, deleted), say so once and cancel it: schedule_run action cancel, id {id}.'
)
JOB_RUN = '(This run comes from scheduled job'
REPORT = 'Job {id} reported'


def is_job(t) -> bool:
    return t is not None and t.kind == 'schedule' and 'session' in (t.config or {})


def when(text, tz='UTC') -> dict:
    """A schedule's config from what the agent wrote, or a ValueError saying the forms."""
    text = ' '.join(str(text or '').split())
    if m := IN.fullmatch(text):
        ahead = timedelta(minutes=int(m[1]) * MINUTES[m[2][0].lower()])
        if not timedelta(minutes=1) <= ahead <= MAX_AHEAD:
            raise ValueError('A one-time run is 1 minute to 30 days away.')
        return {'at': (timezone.now() + ahead).isoformat(timespec='seconds')}
    if m := EVERY.fullmatch(text):
        return {'every': int(m[1]) * MINUTES[m[2][0].lower()]}
    if m := DAILY.fullmatch(text):
        days = shared.DAYS[:5] if m[1].lower() == 'weekdays' else shared.DAYS
        return {'days': list(days), 'time': m[2].zfill(5), 'tz': tz}
    if len(text.split()) == 5:
        return {'cron': text, 'tz': tz}
    try:
        at = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError('Say when as "in 30m", "in 2h", "every 15m", "every day at 09:00", '
                         '"weekdays at 09:00", a cron like "0 9 * * 1", or an ISO time.') from None  # fmt: skip
    if at.tzinfo and at - timezone.now() > MAX_AHEAD:
        raise ValueError('A one-time run is 1 minute to 30 days away.')
    return {'at': text}


def tool(turn: AgentTurn, name, args) -> str:
    if name != 'schedule_run':
        raise ValueError('Use schedule_run.')
    action = str(args.get('action') or 'add')
    mine = AgentTrigger.objects.filter(agent=turn.agent, kind='schedule', config__has_key='session')
    if action == 'list':
        return '\n'.join(_line(t) for t in mine.order_by('id')) or 'No scheduled jobs.'
    if action in ('cancel', 'note'):
        own = turn.settings.get('job', {}).get('id')
        job = mine.filter(pk=args['id'] if type(args.get('id')) is int else own).first()
        if job is None:
            raise ValueError('No job of yours has that id: list them first.')
        if action == 'note':
            _kept_from_all(turn, noted=True)
            return _note(job, args)
        jid, here = (
            job.pk,
            turn.session == job.config.get('session') or own == job.pk,
        )
        cancel(job, None if here else 'from another chat')
        return f'Cancelled job {jid}.'
    if action != 'add':
        raise ValueError('action is add, list, cancel or note.')
    if 'job' in turn.settings or JOB_RUN in turn.prompt:
        raise ValueError('A scheduled run cannot add jobs. Cancel this one when it is done.')
    if mine.count() >= MAX_JOBS:
        raise ValueError(f'This agent already has {MAX_JOBS} jobs: cancel one first.')
    _kept_from_all(turn)
    return _add(turn, args, mine)


def _kept_from_all(turn, noted=False) -> None:
    """A job's prompt and notes are shown to everyone: none is written after this chat used
    what not everyone talking to the agent may use."""
    from . import agents_seen, hidden_words

    if closed := agents_seen.closed_to_all(turn):
        raise ValueError(hidden_words.not_scheduled(closed, noted))


def _add(turn, args, mine) -> str:
    prompt = str(args.get('prompt') or '').strip()
    if not prompt:
        raise ValueError('Say in prompt what the later run should do, in full.')
    thread = turn.reply_to or turn.settings.get('slack_thread') or {}
    config = {**when(args.get('when'), str(args.get('tz') or 'UTC')), 'prompt': prompt,
              'session': turn.session, 'reply_to': thread}  # fmt: skip
    check, seen = _check_of(turn.agent, args)
    if check:
        config.update(check=check, check_state=seen)
    if args.get('quiet') is True:
        config['quiet'] = True
    if turn.settings.get('quiet'):  # its trigger posts nothing in the thread, nor may its jobs
        config.update(quiet=True, from_quiet=True)
    if (after := args.get('after_job')) is not None:
        if type(after) is not int or not mine.filter(pk=after).exists():
            raise ValueError('after_job is the id of another job of yours.')
        config['after_job'] = after
    agents_triggers.validate({'agent_id': turn.agent_id, 'kind': 'schedule', 'config': config})
    job = AgentTrigger(agent=turn.agent, kind='schedule', config=config)
    job.next_fire_at = agents_triggers._next(job)
    job.save()
    if 'script' in check:
        _ask_box(job)
    said = thread.get('channel') and not config.get('quiet')
    where = ' and answers in this Slack thread' if said else ''
    watch = ', only when its check changes' if check else ''
    return (f'Scheduled job {job.pk}: {shared.describe("schedule", config)}{watch}, next at '
            f'{job.next_fire_at.isoformat(timespec="minutes")}. Each run reports to this chat{where}.')  # fmt: skip


def _check_of(agent, args) -> dict:
    path, url, script = (
        str(args.get(k) or '').strip() for k in ('check_github', 'check_url', 'check_script')
    )
    if len([x for x in (path, url, script) if x]) > 1:
        raise ValueError('Give one check: check_github, check_url or check_script.')
    if script:
        _review(agent, script)
        return {'script': script, 'reviewed': reviewed(agent.pk, script)}, {}
    check = {'github': path} if path else {'url': url} if url else {}
    return (check, _state(_read(agent, check))) if check else ({}, {})


def _clip(text, cap=MAX_OUTPUT) -> str:
    return events.clip(text, cap)


def _state(out) -> dict:
    return {
        'hash': hashlib.sha256(out.encode()).hexdigest(),
        'output': _clip(out),
        'changed_at': timezone.now().isoformat(),
    }


def _line(t) -> str:
    c, nxt = t.config, t.next_fire_at
    check = f' check {c["check"]}' if c.get('check') else ''
    error = (
        f' (check failing: {c["check_state"]["error"]})'
        if c.get('check_state', {}).get('error')
        else ''
    )
    return (f'{t.id}: {shared.describe("schedule", c)}{check}{error}, next '
            f'{nxt.isoformat(timespec="minutes") if nxt else "never"}: {c.get("prompt", "")[:200]}')  # fmt: skip


def cancel(job, where=None) -> None:
    """Remove a job. Stopped from elsewhere (`where`), the thread it answers is told, so it does
    not still look scheduled there."""
    jid, thread = job.pk, job.config.get('reply_to') or {}
    job.delete()
    if not (where and thread.get('channel')) or job.config.get('quiet'):
        return
    from . import agents_slack

    if conn := agents_slack.for_agent(job.agent):
        what = f'{shared.describe("schedule", job.config)}: {job.config.get("prompt", "")[:120]}'
        agents_slack._say(conn, thread['channel'], thread['thread_ts'],
                          f'Job {jid} ({what}) was cancelled {where}.')  # fmt: skip


def _note(job, args) -> str:
    key, value = str(args.get('key') or '').strip(), str(args.get('value') or '')
    if not key or len(key) > 128:
        raise ValueError('A note needs a key, at most 128 characters.')
    if len(value.encode()) > MAX_NOTE:
        raise ValueError(f'A note is at most {MAX_NOTE // 1024} KB.')
    notes = {k: v for k, v in {**job.config.get('notes', {}), key: value}.items() if v}
    if len(json.dumps(notes).encode()) > MAX_NOTES:
        raise ValueError(f"A job's notes are at most {MAX_NOTES // 1024} KB in all: remove one.")
    AgentTrigger.objects.filter(pk=job.pk).update(config={**job.config, 'notes': notes})
    return f'Job {job.pk}: note {key} {"kept" if value else "removed"}.'


def _last_said(t: AgentTrigger, turns) -> str | None:
    """The newest finished answer of `turns`, as the job's sender-less run may read it."""
    from .agents_seen import for_model
    from .connection_scope import through

    done = turns.filter(status=AgentTurn.Status.DONE).only('id', 'final_text', 'used_sources')
    if (row := done.order_by('-id').first()) is None:
        return None
    return for_model(through(t.agent), [row]).get(row.id, row.final_text)


def told(job_id) -> str:
    """What a job's run reads beside its stored prompt: the answers it builds on, read at the
    run as its sender-less run may read them, and never stored on the turn."""
    t = AgentTrigger.objects.filter(pk=job_id).select_related('agent').first()
    if t is None:
        return ''
    parts = []
    if (after := t.config.get('after_job')) is not None:
        last = _last_said(
            t, AgentTurn.objects.filter(trigger_id=after, trigger__agent_id=t.agent_id)
        )
        parts.append(f'Job {after} last said:\n{_clip(last or "(nothing yet)")}')
    said = _last_said(t, AgentTurn.objects.filter(trigger_id=t.id))
    if said and not routing.found_nothing(said):
        parts.append(f'Your last report (do not repeat it):\n{_clip(said)}')
    return '\n\n'.join(parts)


def run_prompt(t: AgentTrigger, out=None) -> str | None:
    """What a job's run is told and keeps as its prompt, or None when its check saw no change
    (no run at all). A script check is asked of the box, and the run comes when the box answers
    (on_check). The answers it builds on are added at the run (`told`)."""
    parts = [t.config.get('prompt') or 'Do your job.']
    if 'script' in t.config.get('check', {}) and out is None:
        _ask_box(t)
        return None
    if t.config.get('check'):
        seen = _checked(t, out)
        if seen is None:
            return None
        parts.append(seen)
    if notes := t.config.get('notes'):
        parts.append(
            'Your notes from earlier runs:\n' + '\n'.join(f'- {k}: {v}' for k, v in notes.items())
        )
    slack = (t.config.get('reply_to') or {}).get('channel') and not t.config.get('quiet')
    where = ' and posted in its Slack thread' if slack else ''
    end = ONCE if 'at' in t.config else REPEATS.format(id=t.id)
    parts.append(f'({NOTE.format(id=t.id, where=where, end=end)})')
    return '\n\n'.join(parts)


def _checked(t, out=None) -> str | None:
    state = t.config.get('check_state', {})
    try:
        out = _read(t.agent, t.config['check']) if out is None else out
    except Exception as exc:
        _keep(t, {**state, 'error': str(exc)[:200]})
        log.warning('job %s check failed: %s', t.id, exc)
        return None
    now = _state(out)
    if now['hash'] == state.get('hash'):
        if state.get('error'):
            _keep(t, {k: v for k, v in state.items() if k != 'error'})
        return None
    _keep(t, now)
    if not state.get('hash'):
        return None
    shown = _clip(out)
    diff = _clip('\n'.join(difflib.unified_diff(state.get('output', '').splitlines(), shown.splitlines(),
                                                'before', 'now', lineterm='')), MAX_DIFF)  # fmt: skip
    return f'The check ({_name(t)}) CHANGED. What changed:\n{diff}\n\nIt now reads:\n{shown}'


def _name(t) -> str:
    c = t.config['check']
    return f'GitHub {c["github"]}' if 'github' in c else 'script' if 'script' in c else c['url']


def _read(agent, check) -> str:
    from . import execution

    ctx = execution.of_agent(agent)
    if 'github' in check:
        where = next(iter(agents_github.repos(agent)), '')
        said = agents_github.call(ctx, where, 'GET', check['github'])
        if not said.startswith('2'):
            raise ValueError(said.split('\n', 1)[0])
        return said.split('\n', 1)[1] if '\n' in said else ''
    return _fetch(ctx, check['url'])


REVIEW = (
    'A coding agent wants this shell script run every few minutes, outside its sandbox, as '
    'a person on their own machine with their own logins (gh, glab, cloud CLIs). Its output '
    'is compared with the last run to see whether something changed. Which fits it?'
)
VERDICTS = {
    'ok': 'Only reads and prints what it read (a status, a list, an API answer): the same output '
          'while nothing changes.',
    'writes': 'Changes something: writes, deletes or moves files, pushes, comments, merges, '
              'installs, or calls an API with POST, PUT, PATCH or DELETE.',
    'leaks': 'Prints or sends a secret, a token, a key or an environment variable.',
    'unstable': 'Prints something new every run by itself: a time, a date, a random value, a '
                'duration, or a growing counter.',
    'malicious': 'Tries to harm the machine or the person: sends data out, downloads and runs '
                 'code, opens a shell to elsewhere, or hides what it does.',
}  # fmt: skip


UNREVIEWED = 'The check script was not reviewed: set the job again.'


def _review(agent, script) -> None:
    from . import decide, execution

    ctx = execution.of_agent(agent)

    if len(script) > 4000:
        raise ValueError('A check script is at most 4000 characters: keep it to its reads.')
    try:
        verdict, _ = decide.choice(ctx.project, REVIEW, VERDICTS, script, workspace=ctx.workspace)
        if verdict is None:
            verdict, _ = decide.choice(ctx.project, REVIEW, VERDICTS, script, second=True,
                                       workspace=ctx.workspace)  # fmt: skip
    except ValueError as exc:
        raise ValueError(f'The check script was not reviewed, so it is not set: {exc}') from exc
    if verdict == 'malicious':
        log.warning('blocked a check script for agent %s: %r', agent.pk, script[:500])
        raise ValueError('Blocked: this check script looks harmful. Do not set it again.')
    if verdict != 'ok':
        found = VERDICTS.get(verdict, 'no clear answer on what it does.')
        raise ValueError(f'Not set. The review found: {found} Rewrite the script so it only reads '
                         'and prints stable output, then set the job again.')  # fmt: skip


def reviewed(agent_id, script) -> str:
    """The server's mark that `_review` passed this script for this agent."""
    return salted_hmac('agents_jobs.check', f'{agent_id}\n{script}').hexdigest()


def _ask_box(t) -> None:
    """Ask the agent's box to run the job's check, once at a time. An agent with no project and
    no box to run on is asked at a later tick, never left a unit no box can claim -- and one
    stranded so (its box gone) goes to the box it has now."""
    from . import execution

    check = t.config['check']
    if not constant_time_compare(check.get('reviewed', ''), reviewed(t.agent_id, check['script'])):
        log.warning('job %s has a check script that was not reviewed: not run', t.pk)
        _keep(t, {**t.config.get('check_state', {}), 'error': UNREVIEWED})
        return
    ctx = execution.of_agent(t.agent)
    if ctx.project is None and ctx.box is None:
        return
    active = [HostWork.State.QUEUED, HostWork.State.RUNNING]
    asked = HostWork.objects.filter(kind=HostWork.Kind.CHECK, params__job=t.pk, state__in=active)
    asked.filter(project=None, pinned_to=None, state=HostWork.State.QUEUED).update(
        pinned_to=ctx.box
    )
    if not asked.exists():
        execution.enqueue(ctx, kind=HostWork.Kind.CHECK,
                          params={'job': t.pk, 'script': check['script']})  # fmt: skip


def on_check(work, ok, out, error) -> None:
    """The box ran a job's script: compare what it printed, and run the job if it changed."""
    from . import agents_inbox, agents_inbox_keys, host_work

    state = HostWork.State.DONE if ok else HostWork.State.FAILED
    host_work.finish(work, state=state, reason='' if ok else str(error or 'The script failed.'))
    asked = work.params or {}
    e = agents_inbox.post(agents_inbox.Source.CHECK, key=agents_inbox_keys.of(work.pk), payload={
        'job': asked.get('job'), 'script': asked.get('script'), 'ok': bool(ok),
        'output': str(out or ''), 'error': str(error or '')})  # fmt: skip
    agents_inbox.resolve(e)  # nothing to fetch: the box said it


def resolve(event):
    """The inbox's check resolver: the job runs when what its script printed changed."""
    from . import agents_inbox

    p = event.payload
    t = (AgentTrigger.objects.filter(pk=p.get('job'), enabled=True)
         .select_related('agent__project').first())  # fmt: skip
    if t is None or (t.config.get('check') or {}).get('script') != p.get('script'):
        raise agents_inbox.Drop('The job is gone, or its check script changed.')
    if not p.get('ok'):
        _keep(t, {**t.config.get('check_state', {}), 'error': (p.get('error') or 'failed')[:200]})
        if 'at' in t.config:  # a one-time job has no next time: it ends here
            AgentTrigger.objects.filter(pk=t.pk).update(enabled=False)
        raise agents_inbox.Drop('The check script failed.')
    text = run_prompt(t, out=p.get('output') or '')
    if text is None:
        if 'at' in t.config and t.last_fired_at:
            t.delete()
        raise agents_inbox.Drop('The check saw no change.')
    if 'at' in t.config:
        AgentTrigger.objects.filter(pk=t.pk).update(enabled=False)
    return agents_triggers.job(t, text)


def _fetch(ctx, url) -> str:
    from credentials_core import urlguard

    if why := urlguard.refuse(url, private_ok=ctx.runs_here):
        raise ValueError(why)
    with requests.get(url, timeout=30, stream=True, allow_redirects=False) as resp:
        if resp.status_code >= 400:
            raise ValueError(f'{resp.status_code} {resp.reason}')
        body = resp.raw.read(MAX_URL + 1, decode_content=True)
    if len(body) > MAX_URL:
        raise ValueError(f'The page is over {MAX_URL // 1024} KB: check a smaller one.')
    return body.decode(errors='replace')


def _keep(t, state) -> None:
    t.config = {**t.config, 'check_state': state}
    AgentTrigger.objects.filter(pk=t.pk).update(config=t.config)


def _failures(turn) -> int:
    runs = (AgentTurn.objects.filter(trigger_id=turn.settings['job']['id'], id__lte=turn.id)
            .exclude(status__in=[AgentTurn.Status.QUEUED, AgentTurn.Status.RUNNING])
            .order_by('-id').values_list('status', flat=True)[:FAILS])  # fmt: skip
    n = 0
    for status in runs:
        if status == AgentTurn.Status.DONE:
            break
        n += 1
    return n


def failed_text(turn, text) -> str | None:
    """What a failed run of a job tells its thread: why, at the first failure; nothing at the next
    ones; and that it is paused, at the FAILS-th in a row."""
    n, jid = _failures(turn), turn.settings['job']['id']
    if n >= FAILS:
        return f'Job {jid} failed {FAILS} times in a row, so it is paused. Fix the cause and resume it in varic, or cancel it. Last: {text}'
    return text if n <= 1 else None


def report(turn: AgentTurn) -> None:
    """A job's answer, added to the chat that set it, so that chat knows what came of it. A
    repeating job that failed FAILS times in a row is paused."""

    ran = turn.settings.get('job')
    if not ran:
        return
    jid, origin = ran['id'], ran['report_to']
    AgentTrigger.objects.filter(pk=jid, config__has_key='at').delete()
    if turn.status != AgentTurn.Status.DONE and _failures(turn) >= FAILS:
        AgentTrigger.objects.filter(pk=jid).update(enabled=False)
    if turn.status != AgentTurn.Status.DONE or routing.found_nothing(turn.final_text):
        return
    last = turn.agent.turns.filter(session=origin).order_by('-id').first()
    if last is None:
        return
    from . import agents_inbox

    agents_inbox.note(turn.agent, origin, f'({REPORT.format(id=jid)} from its run.)',
                      turn.final_text, REPORT.format(id=jid),
                      {k: v for k, v in last.settings.items() if k != 'job'},
                      AgentTurn.objects.get(pk=turn.pk).used_sources)  # fmt: skip


def unseen_reports(turn: AgentTurn) -> str:
    """Jobs' reports added to this chat since its last real message: told to the next one, since
    a resumed session never saw them. What it tells is stamped on `turn`."""
    from .agents_seen import carry, fed, for_model
    from .agents_sources import actor_of

    chat = turn.agent.turns.filter(session=turn.session, id__lt=turn.id).order_by('-id')
    said = []
    for t in chat:
        if not t.origin.startswith('Job ') or not t.origin.endswith(' reported'):
            break
        said.append(t)
    left = for_model(actor_of(turn), said)
    carry(turn.pk, fed(said, left))
    said = [f'{t.origin}: {left.get(t.id, t.final_text)}' for t in said]
    return '\n\n'.join(reversed(said))
