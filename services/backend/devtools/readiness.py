"""What a cloud project still needs before varic can work on it: four steps, said truthfully.

The rail's ring and the setup checklist render this and invent nothing. Every sentence is
written here, next to the fact it describes, so a step can never claim more than the row it
read -- a rulebook scan no box has picked up yet says it is waiting, not that it is running.

A plain module (`host_work.py`'s reason): the route is the only caller today, and it should
not take ninja to build or test the answer.
"""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from llm_core.runtime.scrub import NO_AI
from setup_core import transcript as tx

from . import (
    agents_chatgpt,
    box_code,
    box_move,
    host_demand,
    host_work,
    local_box,
    setup_flag,
    setup_inbox,
    setup_models,
    setup_pick,
    setup_store,
    vendor_route,
)
from . import providers as _providers
from .credresolve import ANY_MODEL
from .models import BoxInstallToken, HostWork, ProjectRulebook, ProjectSetupRecipe

TOTAL = 4
#: Something is moving: poll often enough that a finished step shows within a few seconds.
POLL_BUSY_S = 5
#: Nothing is moving: a box coming back or a key being added is the only change left.
POLL_IDLE_S = 30
#: A box that enrolled this recently and has no channel yet is still coming up, not offline.
CONNECT_GRACE_S = 120
#: Longer than this and a reason is a paragraph: the step says what happened, the body says it.
_ONE_LINE = 140
#: What the box reports when IT failed (`host_agent/work.py`): a mount it could not see, a
#: runtime that would not start, a part of varic missing from its install.
BOX_FAULTS = ('box_fault', 'box_incomplete')
BOX_FAULT = 'A problem on the worker, not in your project'
#: A pending scan on a connected box that is handed none (`host_demand.boxes_run_units`).
NOT_RUNNING_SCANS = 'Your worker is connected but isn’t ready to run scans yet'

_PHASES = {
    'cloning': 'Cloning {repo}',
    'thinking': 'Reading the repo',
    'scanned': 'Reading the repo',
    'planned': 'Reading the repo',
    'step_started': 'Running setup steps',
    'step_finished': 'Running setup steps',
    'step_refused': 'Running setup steps',
    'fix_applied': 'Running setup steps',
    'end_check': 'Checking it responds',
    'end_check_waiting': 'Checking it responds',
    'torn_down': 'Finishing up',
    'done': 'Working, open for changes',
}


def _step(key, state, title, detail, reason='', action=None) -> dict:
    return {
        'key': key,
        'state': state,
        'title': title,
        'detail': detail,
        'reason': reason,
        'action': action,
    }


def _ago(when) -> str:
    minutes = int((timezone.now() - when).total_seconds() // 60)
    if minutes < 1:
        return 'just now'
    if minutes < 60:
        return f'{minutes} min ago'
    hours = minutes // 60
    if hours < 24:
        return f'{hours} hr ago'
    days = hours // 24
    return f'{days} day{"s" if days != 1 else ""} ago'


def seen_at(host):
    """The newest sign of life. `last_seen_at` is coarsened to five minutes; the box's own
    report (`observed_at`) is often fresher, and "last seen 4 min ago" for a box heard from a
    minute ago is a lie."""
    stamps = [t for t in (host.last_seen_at, host.observed_at) if t is not None]
    return max(stamps) if stamps else None


def box_view(project) -> dict | None:
    host = project.box
    if host is None:
        return None
    now = timezone.now()
    # Chat reads code from the box, so "online" means it can answer: `box_code.online`, the
    # one rule the picker, Settings and the ops console read too.
    channel = box_code.online(host)
    # Enroll comes seconds before the channel: without this the step flashed "Box offline ·
    # last seen just now" the moment the install command finished.
    connecting = (
        host.enabled
        and not channel
        and BoxInstallToken.objects.filter(
            host=host, used_at__gt=now - timedelta(seconds=CONNECT_GRACE_S)
        ).exists()
    )
    seen = seen_at(host) if host.last_seen_at else None
    return {
        'id': host.id,
        'name': host.name,
        'os': host.os,
        'online': channel,
        'connecting': connecting,
        'last_seen_at': seen.isoformat() if seen else None,
    }


#: Where the project's own server is tested (D2): the step sends a person there, not to keys.
_SERVER_WHERE = 'your server, tested, in Settings → AI → My model'


def _named(providers) -> list:
    """The step's word for each provider, sorted."""
    return sorted(_providers.step_word(p) for p in providers)


def _missing_word(project, provider) -> str:
    """How the step names a vendor still to connect: OpenAI as a ChatGPT sign-in or a key where
    a sign-in is spent (this computer), and as a key a box can be handed everywhere else."""
    if provider != 'openai':
        return _providers.step_word(provider)
    if local_box.runs_here(project):
        return 'a ChatGPT sign-in or an OpenAI key'
    return 'an OpenAI key' + (' (a ChatGPT sign-in runs only projects on your computer)'
                              if agents_chatgpt.stored(project) else '')  # fmt: skip


def _keys_live(project) -> str:
    """Where this project's model keys are added: its own Settings › AI when it spends its own
    keys, else the workspace's (`Project.ai_source`)."""
    from .credresolve import ai_source

    return 'Settings → AI' if ai_source(project) == 'own' else 'Workspace settings → AI providers'


def _credentials(project) -> dict:
    """GitHub, and a credential for every vendor the project's AI actually runs on -- named as
    that vendor, its own server included. A project that builds with ChatGPT read "GitHub and
    Anthropic connected" here; one with no AI selected is told to choose one, nothing else."""
    from . import api

    title = 'Credentials'
    providers = api._harness_providers(project)
    if not providers:
        return _step('credentials', 'todo', title, NO_AI)
    chatgpt = 'openai' in providers and agents_chatgpt.spends(project)
    vendors = _named(set(providers) - {'openai'} if chatgpt else providers)
    if api._credentials_valid(project):
        plan = ['your ChatGPT sign-in'] if chatgpt else []
        return _step(
            'credentials', 'done', title, f'{" and ".join(["GitHub", *vendors, *plan])} connected'
        )
    status = api._credential_status_out(project)
    needs = {p: api._provider_credential_ok(project, status, p) for p in providers}
    # GitHub is a slot in Integrations; model accounts live in Settings → AI providers.
    models = [_missing_word(project, p) for p, ok in sorted(needs.items())
              if not ok and p != 'endpoint']  # fmt: skip
    where = []
    if not status.github_valid:
        where.append('GitHub in Integrations')
    if models:
        where.append(f'{" and ".join(models)} in {_keys_live(project)}')
    if not needs.get('endpoint', True):
        stored = vendor_route.served(project, model=ANY_MODEL).get('base_url')
        where.append(
            _SERVER_WHERE if stored else 'your server in Settings → AI → My model, then Test server'
        )
    detail = (
        f'Connect {", and ".join(where)}'
        if where
        else f'Check the keys in Integrations and {_keys_live(project)}'
    )
    return _step('credentials', 'todo', title, detail)


def _box(project, box) -> dict:
    if box is None or box['last_seen_at'] is None:
        # No reason and no button: the panel draws the install command inline under this row,
        # so setup's own "Open setup" stays the one press on the panel.
        return _step('box', 'waiting', 'Connect a worker', '')
    if box['online']:
        failed = box_move.copy_failed(project)
        if failed is not None:
            # The copy is what chat, the scan and setup all read: a box without it is not
            # done, and saying "online" over a clone git refused hid a bad token or a repo
            # that does not exist (real box, 2026-09-27). Fixing access in Integrations
            # queues the copy again.
            detail, body = _say_once(failed.reason, f'Couldn’t copy the code onto {box["name"]}')
            return _step('box', 'failed', 'Worker', detail, body)
        move = box_move.status(project)
        if move['state'] == 'failed' and move['reason'] != box_move.CANCELLED:
            # Settings said so and the checklist said "online": the move a person asked for did
            # not happen, and that stays on screen until the next one (real box, 2026-09-27).
            return _step(
                'box',
                'failed',
                'Worker',
                f'The move didn’t happen · still on {box["name"]}',
                move['reason'] or box_move.CLONE_FAILED,
            )
        return _step('box', 'done', 'Worker', f'{box["name"]} · {box["os"] or "Linux"} · online')
    if box['connecting']:
        return _step('box', 'waiting', 'Worker', 'Waiting for your worker…')
    return _step(
        'box',
        'offline',
        'Worker offline',
        f'{box["name"]} · last seen {_ago(seen_at(project.box))}',
        'Chat still works, but answers can’t see the code. New work waits and starts the '
        f'moment {box["name"]} reconnects.',
    )


def _waiting(box) -> str:
    """How a queued step says what it is waiting for."""
    if box is not None and box['online']:
        return f'Queued. Starts on its own on {box["name"]}.'
    if box is not None and box['connecting']:
        return f'Queued. Starts when {box["name"]} connects.'
    name = box['name'] if box and box['last_seen_at'] else 'your worker'
    return f'Queued. Starts when {name} is back.'


def _rule_count(*mds: str) -> int:
    """A rule is a `###` heading: the scan writes `## section` / `### rule-id` and the rule's
    bullets under it, then open questions as bare bullets."""
    return sum(1 for md in mds for line in (md or '').splitlines() if line.startswith('### '))


def _say_once(reason: str, summary: str) -> tuple[str, str]:
    """(detail, body) for a reason: a one-liner is the detail and the body stays empty; a
    paragraph gets the summary as its detail and is said in full once, underneath."""
    reason = reason.strip()
    if '\n' not in reason and len(reason) <= _ONE_LINE:
        return reason, ''
    return summary, reason


def _frames_reason(work) -> str:
    """What the run's own progress says stopped it, when the verdict it sent is generic.
    Today that is the end check: the last thing it did was wait for the app, and time ran out."""
    for frame in reversed(work.frames or []):
        event = frame.get('event')
        if event == 'thinking':
            continue
        if event == 'end_check_waiting' and frame.get('budget_s'):
            return f'The app didn’t come up within {frame["budget_s"]}s.'
        return ''
    return ''


def _rulebook(project, box) -> dict:
    from . import api
    from .api import core_rulebook

    rb = ProjectRulebook.objects.filter(project=project).first()
    title = 'Codebase rulebook'
    state = rb.scan_state if rb else 'pending'
    if state == 'ready':
        n = _rule_count(rb.system_md, rb.user_md)
        return _step(
            'rulebook', 'done', title, f'Ready · {n} rule{"s" if n != 1 else ""}' if n else 'Ready'
        )
    if state == 'scanning':
        return _step(
            'rulebook',
            'running',
            'Learning this repo’s conventions…',
            'Usually 3–8 minutes. You can leave this page.',
        )
    if state == 'failed':
        if not api._credential_status_out(project).github_valid:
            detail = f'Couldn’t read {project.github_repo or "this repo"} — check GitHub access'
        else:
            detail = (
                (rb.scan_error or '').strip().splitlines()
                or ['The scan stopped before it finished.']
            )[0][:140]
        return _step(
            'rulebook', 'failed', 'Rulebook didn’t finish', detail, action='retry_rulebook'
        )
    # An online box derives the scan on its next poll (`host_demand`), seconds away: the step
    # says what the box is about to do, not that it is waiting in line.
    online = box is not None and box['online']
    runs = host_demand.boxes_run_units(project.workspace_id)
    if online and runs and project.rulebook_enabled and api.scan_claimable(project):
        return _step(
            'rulebook',
            'running',
            'Learning this repo’s conventions…',
            'Usually 3–8 minutes. You can leave this page.',
        )
    if project.rulebook_enabled and (refused := api._scan_refusal(project)):
        return _step('rulebook', 'blocked', title, refused)
    if project.rulebook_enabled and not api.scan_claimable(project):
        # "Starts on its own" was false here: the scan is credential-gated.
        needs = ' and '.join(['GitHub', *_named(api._harness_providers(project))])
        return _step('rulebook', 'queued', title, f'Starts once {needs} are connected.')
    if box is None or box['last_seen_at'] is None:
        # "…when your box is back" for a box that never came is a return that never happens.
        return _step('rulebook', 'queued', title, 'Starts automatically once your worker connects.')
    if not runs and core_rulebook._rulebook_runner_liveness(project) == 'idle':
        # "Starts when it is back" was false here too: nothing hands this box a scan.
        return _step('rulebook', 'queued', title, NOT_RUNNING_SCANS + '.')
    return _step('rulebook', 'queued', title, _waiting(box))


#: The setup step while its unit waits for a key (`host_work_words.NO_CREDENTIAL` is the why).
NO_KEY_YET = 'Queued. Waiting for an AI provider in this project or its workspace.'


def _setup(project, box) -> dict:
    title = 'Setup'
    active = HostWork.objects.filter(
        project=project, kind=HostWork.Kind.SETUP, state__in=['queued', 'running']
    ).first()
    row = ProjectSetupRecipe.objects.filter(project=project).first()
    extras = setup_store.status_extras(row)
    # The press claims the run slot at once, so `running` on the row means nothing until a
    # box has the unit: a unit still queued is queued, whatever the row says -- unless the box
    # is online, which claims it on its next poll. That press reads as starting, not queued.
    online = box is not None and box['online']
    queued = (
        active is not None
        and active.state == HostWork.State.QUEUED
        and (not online or active.error_kind == 'no_credential')
    )
    resting = active.phase in host_work.RESTING if active is not None else False
    if resting and tx.state(setup_inbox.transcript(row), running=True) == tx.WAITING:
        # The turn ended on a question and it is the person's move: not "working", however
        # long it has been open. A turn that asked nothing is done (`tx.state`).
        return _step(
            'setup', 'waiting', 'Waiting for your answer', 'Reply on How to run to carry on.'
        )
    if resting and row is not None:
        if row.runbook or row.verified_status == 'ok':
            return _step('setup', 'done', title, 'varic can run and check this project')
        # The turn is over without a recipe: the person's move, never a spinner.
        wall = tx.blocked_by(setup_inbox.transcript(row))
        if wall:
            return _step(
                'setup', 'blocked', 'Blocked — needs you', 'Reply on How to run to carry on.', wall
            )
        return _step(
            'setup',
            'waiting',
            'Not finished — needs you',
            'Nothing is saved yet. Reply on How to run to carry on.',
        )
    if not queued and (extras.get('running') or active is not None):
        since = (
            (active and (active.claimed_at or active.created_at))
            or (row and row.run_started_at)
            or timezone.now()
        )
        minutes = int((timezone.now() - since).total_seconds() // 60)
        # No frame yet means the run is at its first step, which is always the clone (the mock's
        # first phase too): never an invented "Starting".
        phase = _PHASES.get(active.phase if active else '', _PHASES['cloning']).format(
            repo=project.github_repo
        )
        so_far = f'{phase} · {f"{minutes} min so far" if minutes else "just started"}'
        if row is not None and (row.runbook or row.verified_status == 'ok'):
            # A RE-run: what was saved still holds while it goes, so the step stays done and
            # the rail does not drop a tick on every re-check.
            return _step('setup', 'done', title, f'Re-checking how to run this · {so_far}')
        return _step('setup', 'running', 'Working out how to run this project…', so_far)
    if active is not None:
        if active.error_kind == 'no_credential':
            return _step('setup', 'queued', title, NO_KEY_YET, active.reason)
        return _step('setup', 'queued', title, _waiting(box))
    if row is not None and (row.runbook or row.verified_status == 'ok'):
        return _step('setup', 'done', title, 'varic can run and check this project')
    if not getattr(project, 'setup_enabled', True):
        return _step(
            'setup',
            'blocked',
            title,
            'Turned off for this project',
            'Setup is turned off for this project.',
        )
    if refused := setup_models.refusal(project):
        return _step('setup', 'blocked', title, refused.split('. ')[0], refused)
    if missing := setup_pick.missing(project):
        # Setup's own model, picked in How to run, lacks its credential here (R732).
        return _step('setup', 'blocked', title, missing.split('. ')[0], missing)
    if not setup_flag.cage_enabled():
        return _step(
            'setup', 'blocked', title, 'Not available on this deployment', setup_store.CAGE_OFF
        )
    last = extras.get('last_attempt') or {}
    if last.get('state') == 'failed':
        reason = last.get('reason') or 'The last run stopped before it finished.'
        if last.get('blocked'):
            # A wall the run named (a config it may not change, a version it cannot install):
            # it needs a person, not a network. Try again is for after they have changed it.
            return _step(
                'setup',
                'blocked',
                title,
                'Needs a change only you can make',
                reason,
                'retry_setup',
            )
        work = (
            HostWork.objects.filter(project=project, kind=HostWork.Kind.SETUP)
            .order_by('-id')
            .first()
        )
        if work is not None and work.error_kind in BOX_FAULTS:
            # The box or varic failed, not the project: said as ours, never as the person's.
            return _step('setup', 'failed', 'Setup didn’t finish', BOX_FAULT, reason, 'retry_setup')
        if work is not None and work.error_kind not in ('host_lost', 'no_credential'):
            reason = _frames_reason(work) or reason
        detail, body = _say_once(reason, 'The run stopped before it worked.')
        return _step('setup', 'failed', 'Setup didn’t finish', detail, body, 'retry_setup')
    copy = box_move.copy_failed(project) if box is not None else None
    if copy is not None:
        # Setup starts from the box's copy of the code: Start setup over a copy git refused is
        # a press that can only fail the same way (real box, 2026-09-27).
        return _step(
            'setup',
            'blocked',
            title,
            f'Waiting for the code on {box["name"]}',
            copy.reason or box_move.CLONE_FAILED,
        )
    if box is not None and box['online']:
        return _step(
            'setup',
            'todo',
            'Set up how to run this project',
            f'About 5–15 minutes on {box["name"]}',
            'Works out how to install, run and check this project, so varic can verify its own changes.',
            'start_setup',
        )
    return _step(
        'setup',
        'blocked',
        'How to run your app',
        'Needs your worker first',
        'varic works out how to install and start your app, so it can test its own changes.',
        'queue_setup',
    )


def readiness(project) -> dict:
    if local_box.runs_here(project):
        # Its folder is on this computer: the same shape, read from here.
        from . import readiness_local

        return readiness_local.readiness(project)
    box = box_view(project)
    steps = [
        _credentials(project),
        _box(project, box),
        _rulebook(project, box),
        _setup(project, box),
    ]
    # An offline box is still a box: it counts toward the ring, which turns amber instead.
    done = sum(1 for s in steps if s['state'] in ('done', 'offline'))
    busy = any(s['state'] in ('running', 'queued') for s in steps)
    return {
        'complete': done == TOTAL and bool(box and box['online']),
        'done_count': done,
        'total': TOTAL,
        'poll_s': POLL_BUSY_S if busy else POLL_IDLE_S,
        'workspace_id': project.workspace_id,
        'box': box,
        'steps': steps,
    }
