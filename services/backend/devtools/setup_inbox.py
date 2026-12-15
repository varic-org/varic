"""A cloud setup conversation: what the person says to the box running it, and its transcript.

The laptop hands a message straight to the conversation in its own process
(`orchestrator.setup_inbox`). Here the conversation runs on a box that only ever calls OUT, so a
message waits on the unit (`HostWork.inbox`) and rides the answer to the box's next H4 post.
The box acks the highest id it has handed its conversation on the post after; until then every
answer repeats the item, and the box drops an id it has had. At least once, applied once.

The transcript is built HERE from the frames the box posts, with `setup_core.transcript` -- the
function the laptop uses -- and kept on the project row (`run_detail['transcript']`), because
`HostWork.frames` is a tail that drops its head and a reload must rebuild the whole thread.

A plain module, for `setup_store.py`'s reason: no ninja here.
"""

from __future__ import annotations

import logging

from django.db import transaction

from setup_core import ask_keys
from setup_core import transcript as tx
from setup_core.redact import Redactor, lift, split_lifted, unsafe_name

from . import app_env, setup_follow, setup_live, setup_store
from .models import HostWork, ProjectCredential, ProjectSetupRecipe

log = logging.getLogger(__name__)

_MAX_TEXT = 4000


def _row(project):
    return ProjectSetupRecipe.objects.filter(project=project).first()


def transcript(row) -> list:
    return list(((row and row.run_detail) or {}).get('transcript') or [])


def _stored(project) -> dict:
    cred = ProjectCredential.objects.filter(project=project).first()
    return dict(cred.app_env) if cred is not None else {}


#: Per project, the values its stored env masks, keyed by when that env last changed: a box
#: posts every second while it runs, and decrypting `app_env` for each post is the cost.
_SEEDED: dict = {}


def _redactor(project, secrets=None) -> Redactor:
    """What masks a frame: the project's secret-named variables, and `secrets` just given."""
    stamp = (
        ProjectCredential.objects.filter(project=project)
        .values_list('updated_at', flat=True)
        .first()
    )
    hit = _SEEDED.get(project.pk)
    if hit is None or hit[0] != stamp:
        seeded = Redactor()
        seeded.seed(_stored(project))
        hit = _SEEDED[project.pk] = (stamp, seeded.known())
    r = Redactor()
    for value in [*hit[1], *(secrets or {}).values()]:
        r.add(value, sure=True)
    return r


def masked(project, frames, secrets=None) -> list:
    """Frames as they may be kept: known and obvious secret values masked."""
    frames = list(frames or [])
    return _redactor(project, secrets).event(frames) if frames else frames


def _store_secrets(work: HostWork, secrets: dict) -> None:
    """Keep what the person gave the box on the project, then mask it in what was kept before
    it was saved (their own message quoting it, the frame tail). The box's `save_secret` adds
    names; it never replaces one, nor saves one that changes how commands run."""
    kept, stored = {}, _stored(work.project)
    for name, value in (secrets or {}).items():
        if unsafe_name(name) or (name in stored and stored[name] != value):
            log.warning('setup secret %s for project %s not saved', name, work.project_id)
            continue
        try:
            app_env.merge(work.project, {name: value})
        except app_env.AppEnvRefused as exc:
            log.warning('setup secret for project %s refused: %s', work.project_id, exc)
            continue
        kept[name] = value
    if not kept:
        return
    r = _redactor(work.project, kept)
    with transaction.atomic():
        row = ProjectSetupRecipe.objects.select_for_update().filter(project=work.project).first()
        if row is not None and (row.run_detail or {}).get('transcript'):
            detail = dict(row.run_detail)
            detail['transcript'] = r.event(detail['transcript'])
            row.run_detail = detail
            row.save(update_fields=['run_detail', 'updated_at'])
        fresh = HostWork.objects.select_for_update().get(pk=work.pk)
        fresh.frames = r.event(list(fresh.frames or []))
        fresh.save(update_fields=['frames', 'updated_at'])


def lifted(project, text: str) -> tuple[str, list, list]:
    """`(message, names, kept)`: a message with the credentials typed into it stored on the
    project and masked, BEFORE the message is kept anywhere (unit params, the inbox, the row). A
    name the project refuses stays masked and is left out: the agent is told nothing it cannot
    use. A name the project already has is not replaced (`kept`: the agent asks with the card)."""
    text, found = lift(str(text or '')[:_MAX_TEXT])
    if not found:
        return text, [], []
    found, kept = split_lifted(found, _stored(project))
    names = []
    for name, value in found.items():
        try:
            app_env.merge(project, {name: value})
        except app_env.AppEnvRefused as exc:
            log.warning('setup secret for project %s refused: %s', project.pk, exc)
            continue
        names.append(name)
    return text, names, kept


def _answer(project, history: list, answer: dict) -> tuple:
    """`(value, secrets, kept)` for an answer, before anything keeps it: a secret card's value
    stored and said as `saved`/`skipped`; a credential typed into an ordinary answer lifted out
    like one in a message."""
    ask = tx.ask_of(history, str(answer.get('id') or ''))
    if ask and ask.get('kind') == 'secret':
        return _secret_value(project, history, answer), [], []
    value = answer.get('value')
    return lifted(project, value) if isinstance(value, str) else (value, [], [])


def _secret_value(project, history: list, answer: dict):
    """An answer to a secret ask: a value typed into the card is stored here and goes no
    further -- the box, the inbox and the transcript only ever see `saved`."""
    value = answer.get('value')
    ask = tx.ask_of(history, str(answer.get('id') or ''))
    if not ask or ask.get('kind') != 'secret' or value == tx.SAVED:
        return value
    text = str(value or '').strip()
    if text.lower() in tx.DECLINED:
        return 'skipped'
    if unsafe_name(str(ask.get('name') or '')):
        return 'skipped'
    try:
        app_env.merge(project, {str(ask.get('name') or ''): text})
    except app_env.AppEnvRefused as exc:
        log.warning('setup secret answer for project %s refused: %s', project.pk, exc)
        return 'skipped'
    return tx.SAVED


def _queue(project, item: dict) -> None:
    with transaction.atomic():
        row, _ = ProjectSetupRecipe.objects.select_for_update().get_or_create(project=project)
        detail = dict(row.run_detail or {})
        detail['queued'] = [*(detail.get('queued') or []), item]
        row.run_detail = detail
        row.save(update_fields=['run_detail', 'updated_at'])


def drop_queued(project) -> None:
    """The queued opening went into a run that was not claimed yet (no box): taken."""
    with transaction.atomic():
        row = ProjectSetupRecipe.objects.select_for_update().filter(project=project).first()
        if row is not None and (row.run_detail or {}).get('queued'):
            row.run_detail = {k: v for k, v in row.run_detail.items() if k != 'queued'}
            row.save(update_fields=['run_detail', 'updated_at'])


def deliver(project, body: dict) -> dict | None:
    """Queue `say`/`answer` on the live unit: `{'delivered': True}`. Once its Stop is pressed,
    what is said is never handed to it -- it would be heard and thrown away -- but kept as the
    opening of the next run: `{'next': True}`. None when there is no unit to take it."""
    said = str(body.get('say') or '').strip()[:_MAX_TEXT]
    answer = body.get('answer') if isinstance(body.get('answer'), dict) else None
    if not (said or (answer and answer.get('id'))):
        return None
    work = setup_follow.active_unit(project)
    if work is None:
        return None
    said, secrets, kept = lifted(project, said)
    history = transcript(_row(project))
    value, a_secrets, a_kept = (
        _answer(project, history, answer) if answer and answer.get('id') else (None, [], [])
    )
    _keep_repo_image(project, history, answer, value)
    lift = {k: v for k, v in (('secrets', secrets), ('kept', kept)) if v}
    a_lift = {k: v for k, v in (('secrets', a_secrets), ('kept', a_kept)) if v}
    with transaction.atomic():
        work = HostWork.objects.select_for_update().filter(pk=work.pk).first()
        if work is None or work.state not in setup_follow.ACTIVE:
            return None
        stopping = work.cancel_requested
        if not stopping:
            items = list(work.inbox or [])
            n = max([i.get('id', 0) for i in items] + [work.inbox_acked]) + 1
            if said:
                items.append({'id': n, 'kind': 'say', 'text': said, **lift})
                n += 1
            if answer and answer.get('id'):
                ask_id = str(answer['id'])
                items.append(
                    {
                        'id': n,
                        'kind': 'answer',
                        'ask_id': ask_id,
                        'value': value,
                        # What the box says instead when the ask is no longer open there.
                        'text': tx.answer_message(history, ask_id, value),
                        **a_lift,
                    }
                )
            work.inbox = items
            work.save(update_fields=['inbox', 'updated_at'])
    if not stopping:
        return {'delivered': True}
    if said:
        _queue(project, {'text': said, 'echo': True, **lift})
    else:
        text = tx.answer_message(history, str(answer['id']), value)
        _queue(project, {'text': text, 'echo': False, **a_lift})
    return {'next': True}


def _ack(work: HostWork, upto: int) -> HostWork:
    if upto <= work.inbox_acked:
        return work
    with transaction.atomic():
        work = HostWork.objects.select_for_update().get(pk=work.pk)
        if upto > work.inbox_acked:
            work.inbox_acked = upto
            work.inbox = [i for i in work.inbox or [] if i.get('id', 0) > upto]
            work.save(update_fields=['inbox', 'inbox_acked', 'updated_at'])
    return work


def record_frames(project, frames, own: bool = False) -> None:
    """Fold fresh frames into the row's transcript (and the digest a pause or Stop leaves).
    `own`: frames Varic wrote itself (`setup_live`), kept on a project that never ran too."""
    wanted = [f for f in frames or [] if isinstance(f, dict) and tx.entries(f)]
    ended = [
        f
        for f in frames or []
        if isinstance(f, dict) and f.get('event') in ('paused', 'stopped') and f.get('digest')
    ]
    if not wanted:
        return
    with transaction.atomic():
        if own:
            ProjectSetupRecipe.objects.get_or_create(project=project)
        row = ProjectSetupRecipe.objects.select_for_update().filter(project=project).first()
        if row is None:
            return
        detail = dict(row.run_detail or {})
        history = list(detail.get('transcript') or [])
        for f in wanted:
            tx.add(history, f)
        detail['transcript'] = history
        if ended:
            detail['digest'] = str(ended[-1].get('digest') or '')
        row.run_detail = detail
        row.save(update_fields=['run_detail', 'updated_at'])


def _checkpoint(work: HostWork, payload: dict) -> dict | None:
    """A verified result mid-conversation, recorded through the Record press's own refusals."""
    if not payload or not payload.get('verified'):
        return None
    try:
        setup_store.record(
            work.project,
            runbook=str(payload.get('runbook') or ''),
            plan=dict(payload.get('plan') or {}),
            verified=True,
            machine=payload.get('machine') or {'where': 'cage'},
            commit=str(payload.get('commit') or ''),
        )
    except setup_store.SetupRefused as exc:
        return {'stored': False, 'why': str(exc)}
    return {'stored': True, 'why': ''}


def on_progress(
    work: HostWork, *, frames, fresh: bool, inbox_ack: int, checkpoint: dict, secrets=None
):
    """H4 for a setup unit: `(undelivered inbox items, what became of a checkpoint)`. `frames`
    are already `masked`; `secrets` are stored on the project and masked in what was kept."""
    if setup_store.deleted(work.project):
        return [], None
    if fresh:
        record_frames(work.project, _naming_rule(work.project, frames))
    if secrets:
        _store_secrets(work, secrets)
    work = _ack(work, inbox_ack)
    recorded = _checkpoint(work, checkpoint)
    return [i for i in work.inbox or [] if i.get('id', 0) > work.inbox_acked], recorded


def _naming_rule(project, frames) -> list:
    """The issue-key rule setup read in the repository, kept the moment it is read
    (`issue_key_rule.note_found`): a suggestion, not a line of the transcript."""
    from . import issue_key_rule

    kept = []
    for f in frames:
        if isinstance(f, dict) and f.get('event') == 'naming_rule':
            issue_key_rule.note_found(project, f.get('found'))
        else:
            kept.append(f)
    return kept


def opening(project, body: dict) -> dict:
    """What a new run starts from, as unit params: the first message, whether it is the
    person's own words, and -- when it continues a thread -- the transcript and digest. What was
    said while the last run's Stop landed (`deliver`) leads, in order; an empty `say` starts a
    run from it alone."""
    said = str(body.get('say') or '').strip()[:_MAX_TEXT]
    answer = body.get('answer') if isinstance(body.get('answer'), dict) else None
    detail = (_row(project) and _row(project).run_detail) or {}
    queued = list(detail.get('queued') or [])
    if not said and not answer and not queued:
        return {}
    seed = list(detail.get('transcript') or [])
    # The digest the last run left when it paused or was stopped; a claim clears it, so one
    # that ended without leaving one (it crashed) is resumed from its transcript instead.
    digest = str(detail.get('digest') or '') or tx.digest(seed)
    items = list(queued)
    if said:
        note, secrets, kept = lifted(project, said)
        items.append({'text': note, 'echo': True, 'secrets': secrets, 'kept': kept})
    elif answer:
        ask_id = str(answer.get('id') or '')
        value, secrets, kept = _answer(project, seed, answer)
        text = tx.answer_message(seed, ask_id, value)
        items.append({'text': text, 'echo': False, 'secrets': secrets, 'kept': kept})
        tx.add(seed, {'event': 'answered', 'id': ask_id, 'value': value})
    lead = tx.join(items)
    out = {'note': lead['note'], 'echo': lead['echo'], 'digest': digest, 'transcript': seed}
    return {**out, **{k: lead[k] for k in ('secrets', 'kept') if lead[k]}}


def status(project, row, running: bool) -> dict:
    """The conversation half of `/setup/status/`, in the laptop's exact keys."""
    history = transcript(row)
    detail = (row and row.run_detail) or {}
    out = tx.view(history, running)
    out['queued_messages'] = tx.queued_view(detail.get('queued'))
    never_ran = row is None or (
        not (row.runbook or '').strip() and row.run_state == ProjectSetupRecipe.RunState.IDLE
    )
    work = setup_follow.active_unit(project)
    ran = not never_ran or work is not None
    # Stop taken, run not ended yet: the server's word, so a reload still says "stopping".
    out['stopping'] = bool(running and work is not None and work.cancel_requested)
    out['first_time'], out['mode'] = tx.first_time(
        history=history, running=running, ran=ran, mode=str(detail.get('mode') or '')
    )
    out['autonomy'] = autonomy(project)
    out['live_status'] = setup_live.view(work)
    return out


#: Auto / Manual (R439). Kept on the row across runs (`setup_store._REMEMBERED`).
AUTONOMY = ('auto', 'manual')


def autonomy(project) -> str:
    """The project's Auto / Manual; Manual until someone chose Auto."""
    row = _row(project)
    value = str(((row and row.run_detail) or {}).get('autonomy') or '')
    return value if value in AUTONOMY else 'manual'


def set_autonomy(project, value: str) -> dict:
    """Remember it, and hand it to the live unit on its next beat: the box's conversation
    follows it from its next step. A box too old to know the item ignores it (Manual)."""
    with transaction.atomic():
        row, _ = ProjectSetupRecipe.objects.select_for_update().get_or_create(project=project)
        row.run_detail = {**(row.run_detail or {}), 'autonomy': value}
        row.save(update_fields=['run_detail', 'updated_at'])
    work = setup_follow.active_unit(project)
    if work is not None:
        with transaction.atomic():
            work = HostWork.objects.select_for_update().filter(pk=work.pk).first()
            if work is not None and work.state in setup_follow.ACTIVE:
                items = list(work.inbox or [])
                n = max([i.get('id', 0) for i in items] + [work.inbox_acked]) + 1
                work.inbox = [*items, {'id': n, 'kind': 'autonomy', 'value': value}]
                work.save(update_fields=['inbox', 'updated_at'])
    return {'autonomy': value}


#: Setup in the repository's own image: asked once per project on the box (`repo-image:` card).
REPO_IMAGE = ('yes', 'no', '')


def repo_image(project) -> str:
    """'yes' / 'no' once the person answered the card, '' until then."""
    value = str(((_row(project) and _row(project).run_detail) or {}).get('repo_image') or '')
    return value if value in REPO_IMAGE else ''


def set_repo_image(project, value: str) -> dict:
    with transaction.atomic():
        row, _ = ProjectSetupRecipe.objects.select_for_update().get_or_create(project=project)
        row.run_detail = {**(row.run_detail or {}), 'repo_image': value}
        row.save(update_fields=['run_detail', 'updated_at'])
    return {'repo_image': value}


def _keep_repo_image(project, history: list, answer: dict | None, value) -> None:
    ask = tx.ask_of(history, str((answer or {}).get('id') or ''))
    got = ask_keys.repo_image_choice(ask, project.pk, value)
    if got:
        set_repo_image(project, got)


def choose(project, mode: str) -> None:
    """ "I'll tell you how", kept on the row until the first message starts a run (the claim
    replaces `run_detail`)."""
    row, _ = ProjectSetupRecipe.objects.get_or_create(project=project)
    row.run_detail = {**(row.run_detail or {}), 'mode': mode}
    row.save(update_fields=['run_detail', 'updated_at'])
