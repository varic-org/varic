"""What a project on this computer still needs: `readiness.py`'s four steps and shape, with
the project folder where a cloud project has its box.

Only for a project `local_box.runs_here` -- its folder and its runner are on the machine this
backend runs on, so every sentence is read from this disk and this database. The keys, states
and actions are the ones the panel already draws for a local project
(`orchestrator/local_readiness.py`): `repo` is the folder step, and `box` and `workspace_id`
are null so the panel offers no server to connect.
"""

from __future__ import annotations

import os
import shutil

from django.utils import timezone

from llm_core.runtime.scrub import NO_AI
from setup_core import transcript as tx

from . import (
    agents_chatgpt,
    host_work,
    local_box,
    providers,
    setup_follow,
    setup_inbox,
    setup_models,
    setup_pick,
    setup_store,
    vendor_route,
)
from .credresolve import ANY_MODEL
from .models import HostWork, ProjectRulebook, ProjectSetupRecipe
from .readiness import _PHASES as _CLOUD_PHASES
from .readiness import POLL_BUSY_S, POLL_IDLE_S, TOTAL, _rule_count, _say_once, _step

#: The Integrations row's own words (`ClaudeAccess/claudeAccess.ts`: `COPY.short`,
#: `stateWords`): the step's detail is that row's line, `{choice} · {state}`, so the two
#: surfaces cannot name one credential two ways. No "checked 2m ago": this is served text.
_SUBSCRIPTION = 'Claude subscription'
_API_KEY = 'API key'
_NOT_CONNECTED = 'Not connected'
_WORKING = 'Working'
_TOKEN_SAVED = 'Saved — checked on the first run'
_TOKEN_REFUSED = 'Claude did not accept this token on the last run'
_KEY_UNCHECKED = 'Saved — not checked yet'
#: A vendor key other than Anthropic's has no check (`credentialState/verdict.ts`).
_KEY_SAVED = 'Saved — no check for this one'
#: The vendors a project's AI can run on, as Integrations names them; its own server as
#: My model does.
_VENDOR = {p['id']: p['long_label'] for p in providers.REGISTRY}
_SERVER = 'endpoint'


def _held(project, provider, status) -> bool:
    """Whether the credential for a vendor other than Claude is there: its key (for OpenAI, or
    its ChatGPT sign-in), or for the project's own server a stored server whose selected models
    passed Test server."""
    if provider == _SERVER:
        return status.endpoint_ready
    return provider in status.provider_keys_set or (
        provider == 'openai' and agents_chatgpt.spends(project)
    )


def _other_vendors(project, providers, status) -> dict:
    """The step for a project whose AI runs no Claude model: the vendors it does run on,
    and whether each one's credential is there. Nothing here is Claude's to connect."""
    names = [_VENDOR.get(p, p) for p in sorted(providers)]
    missing = [p for p in sorted(providers) if not _held(project, p, status)]
    keys = [_VENDOR.get(p, p) for p in missing if p != _SERVER]
    if keys:
        return _step(
            'credentials',
            'todo',
            f'Connect {" and ".join(keys)}',
            f'{_API_KEY} · {_NOT_CONNECTED}',
            ('Sign in with ChatGPT, or add the key, in Settings → AI providers.'
             if 'openai' in missing else 'Add the key in Settings → AI providers.'),
        )  # fmt: skip
    if missing and not vendor_route.served(project, model=ANY_MODEL).get('base_url'):
        return _step(
            'credentials',
            'todo',
            'Connect your server',
            'Your server · Not connected',
            'Connect your server in Settings → AI → My model, then run Test server on its model.',
        )
    if missing:
        return _step(
            'credentials',
            'todo',
            'Test your server',
            'Your server · Not tested',
            'Run Test server in Settings → AI → My model on the model this project uses.',
        )
    detail = 'Your server · Tested' if set(providers) == {_SERVER} else f'{_API_KEY} · {_KEY_SAVED}'
    if 'openai' in providers and agents_chatgpt.spends(project):
        detail = 'ChatGPT sign-in · Saved'
    return _step('credentials', 'done', ' and '.join(names), detail)


def _credentials(project) -> dict:
    from . import api
    from .api import core_token_run

    def step(state, title, words, body=''):
        choice = _SUBSCRIPTION if api._spends_subscription(project) else _API_KEY
        return _step('credentials', state, title, f'{choice} · {words}', body)

    # `done` is the run gate's own answer (`_credentials_valid`), so the step cannot say
    # connected while a ticket is refused.
    ok = api._credentials_valid(project)
    status = api._credential_status_out(project)
    providers = api._harness_providers(project)
    if not providers:
        return _step(
            'credentials',
            'todo',
            'Choose this project’s AI',
            'No AI chosen',
            NO_AI,
        )
    if 'anthropic' not in providers:
        return _other_vendors(project, providers, status)
    # A crew that also runs another vendor's model names every vendor it needs.
    others = sorted(set(providers) - {'anthropic'})
    missing = [_VENDOR.get(p, p) for p in others if not _held(project, p, status)]
    claude = ' and '.join(['Claude', *(_VENDOR.get(p, p) for p in others)])
    connect = 'Connect ' + ' and '.join(['Claude', *missing])
    if api._spends_subscription(project):
        worked_at, refused = core_token_run._token_verdict(project)
        if status.subscription_set and refused:
            return step(
                'todo',
                'Reconnect Claude',
                _TOKEN_REFUSED,
                'Connect your Claude subscription again in Settings → AI providers, or switch this '
                'project to an API key there.',
            )
        if ok:
            return step('done', claude, _WORKING if worked_at else _TOKEN_SAVED)
        if status.subscription_set:
            return _step(
                'credentials',
                'todo',
                'Add a key for the other models',
                'This project also uses a model that is not Claude. In Settings → AI providers',
            )
        return step('todo', connect, _NOT_CONNECTED)
    if ok:
        return step('done', claude, _WORKING)
    if missing and status.anthropic_set and status.anthropic_valid:
        return _other_vendors(project, others, status)
    if status.anthropic_set and not status.anthropic_valid:
        # A key is stored; its check failed or could not reach the vendor. Nothing runs on
        # it until a check passes (the same rule as hosted), so say that, not "add a key".
        error = status.last_validation_error
        return step(
            'todo',
            'Check your API key',
            f'Rejected — {error}' if error else _KEY_UNCHECKED,
            'A key is saved, but its check did not pass, so nothing runs on it yet. Check '
            'it again in Settings → AI providers.',
        )
    return step('todo', connect, _NOT_CONNECTED)


def _folder(repo: str) -> dict:
    """`done` only for a folder `local_box.folder_problem` passes -- the test a create
    applies, read from the disk on every call."""
    problem = local_box.folder_problem(repo)
    if problem in (local_box.MISSING, local_box.UNREADABLE):
        return _step(
            'repo',
            'failed',
            'Can’t read the project folder',
            repo,
            'The folder was moved, deleted or is not readable. Put it back, or create the '
            'project again from where it lives now.',
        )
    if problem == local_box.LINKED:
        return _step(
            'repo',
            'failed',
            'Not the repository’s main folder',
            repo,
            'This folder is a linked git worktree or a submodule. Create the project again '
            'from the repository’s main folder.',
        )
    if problem:
        return _step(
            'repo',
            'failed',
            'Not a git repository',
            repo,
            'varic works on branches, so the folder needs git. Run `git init` in it.',
        )
    if shutil.which('git') is None:
        return _step(
            'repo',
            'failed',
            'Git isn’t installed',
            'varic needs git on this computer',
            'Install git, then come back.',
        )
    return _step('repo', 'done', 'Project folder', repo.replace(os.path.expanduser('~'), '~', 1))


def _rulebook(project, folder_ok: bool) -> dict:
    from . import api
    from .api import core_rulebook

    rb = ProjectRulebook.objects.filter(project=project).first()
    title = 'Codebase rulebook'
    state = rb.scan_state if rb else 'none'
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
    if not folder_ok:
        return _step('rulebook', 'blocked', title, 'Needs the project folder first')
    if rb is None or not project.rulebook_enabled:
        return _step(
            'rulebook',
            'todo',
            title,
            'Turned off for this project',
            'Reads the folder once and writes down its conventions, so every change follows '
            'them. Turn it on in the project’s settings.',
        )
    if state == 'failed':
        detail = ((rb.scan_error or '').strip().splitlines() or [''])[0][:140]
        # Retry is the rescan route, which refuses without the scan's model credential:
        # offer it only when it would be taken.
        retry = api.scan_claimable(project)
        return _step(
            'rulebook',
            'failed',
            'Rulebook didn’t finish',
            detail or 'The scan stopped before it finished.',
            '' if retry else 'Connect model access first, then try again.',
            action='retry_rulebook' if retry else None,
        )
    if refused := api._scan_refusal(project):
        return _step('rulebook', 'blocked', title, refused)
    if not api.scan_claimable(project):
        return _step('rulebook', 'queued', title, 'Starts once model access is connected.')
    if core_rulebook._rulebook_runner_liveness(project) == 'live':
        return _step('rulebook', 'queued', title, 'Queued. Starts on its own on this computer.')
    return _step(
        'rulebook', 'queued', title, 'Queued. Starts when varic is running this project here.'
    )


#: What the agent on this computer is doing, by the phase it last reported. No clone: the
#: code is the folder, so a run with no frame yet is reading it.
_PHASES = {**_CLOUD_PHASES, 'cloning': 'Reading the folder'}


def _setup(project, folder_ok: bool) -> dict:
    """`readiness._setup` for a run on this machine: the same states and actions, with no
    box to name, no cage flag and no clone. Every action offered is one `/setup/capture/`
    takes for this project."""
    title = 'Setup'
    active = setup_follow.active_unit(project)
    row = ProjectSetupRecipe.objects.filter(project=project).first()
    extras = setup_store.status_extras(row)
    saved = row is not None and bool(row.runbook or row.verified_status == 'ok')
    history = setup_inbox.transcript(row)
    if active is not None and active.phase in host_work.RESTING:
        if tx.state(history, running=True) == tx.WAITING:
            return _step(
                'setup', 'waiting', 'Waiting for your answer', 'Reply on How to run to carry on.'
            )
        if saved:
            return _step('setup', 'done', title, 'varic can run and check this project')
        wall = tx.blocked_by(history)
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
    if active is not None and active.state == HostWork.State.QUEUED and active.error_kind:
        # Waiting on Claude being connected, or on the agent Varic restarts: its sentence.
        return _step('setup', 'queued', title, 'Queued. Starts on its own.', active.reason)
    if active is not None or extras.get('running'):
        since = (
            (active and (active.claimed_at or active.created_at))
            or (row and row.run_started_at)
            or timezone.now()
        )
        minutes = int((timezone.now() - since).total_seconds() // 60)
        phase = _PHASES.get(active.phase if active else '', _PHASES['cloning'])
        so_far = f'{phase} · {f"{minutes} min so far" if minutes else "just started"}'
        if saved:
            return _step('setup', 'done', title, f'Re-checking how to run this · {so_far}')
        return _step('setup', 'running', 'Working out how to run this project…', so_far)
    if saved:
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
    if not folder_ok:
        return _step('setup', 'blocked', title, 'Needs the project folder first')
    last = extras.get('last_attempt') or {}
    if last.get('state') == 'failed':
        reason = last.get('reason') or 'The last run stopped before it finished.'
        if last.get('blocked'):
            return _step(
                'setup', 'blocked', title, 'Needs a change only you can make', reason, 'retry_setup'
            )
        detail, body = _say_once(reason, 'The run stopped before it worked.')
        return _step('setup', 'failed', 'Setup didn’t finish', detail, body, 'retry_setup')
    return _step(
        'setup',
        'todo',
        'Set up how to run this project',
        'About 5–15 minutes on this computer',
        'Works out how to install, run and check this project, so varic can verify its own '
        'changes. It works in a temporary copy and never changes your folder.',
        'start_setup',
    )


def readiness(project) -> dict:
    folder = _folder(local_box.repo_path(project))
    steps = [
        _credentials(project),
        folder,
        _rulebook(project, folder['state'] == 'done'),
        _setup(project, folder['state'] == 'done'),
    ]
    done = sum(1 for s in steps if s['state'] == 'done')
    busy = any(s['state'] in ('running', 'queued') for s in steps)
    return {
        'complete': done == TOTAL,
        'done_count': done,
        'total': TOTAL,
        'poll_s': POLL_BUSY_S if busy else POLL_IDLE_S,
        'workspace_id': None,
        'box': None,
        'steps': steps,
    }
