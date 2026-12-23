"""The rulebook scan as a unit of worker work (`HostWork.Kind.RULEBOOK_SCAN`): queued when a
rulebook is waiting to be written, held back at the claim until it can run, and written to the
project's rulebook when the worker answers.

`ProjectRulebook.scan_state` is what the pages read: `pending` while the unit waits,
`scanning` once a worker holds it, then `ready` or `failed`.
"""

from __future__ import annotations

import logging

from django.db import transaction
from django.utils import timezone

from . import execution, host_work
from . import model_catalog_gen as catalog
from .models import HostWork, ProjectRulebook

log = logging.getLogger('varic.devtools')

Kind = HostWork.Kind.RULEBOOK_SCAN
State = HostWork.State

#: How many times a scan whose worker vanished is queued again before it stops by name.
MAX_ATTEMPTS = 5

TURNED_OFF = 'Turned off for this project'
NEEDS_GITHUB = 'Waiting for GitHub access'
NEEDS_MODEL = 'Waiting for model access'
NO_OUTPUT = 'The scan returned no rules.'


def queue(project):
    """The unit for this project's waiting scan, or None when no scan is waiting. Queued
    whatever is connected: the claim holds it until the model and the code can be reached."""
    waiting = ProjectRulebook.objects.filter(project=project, scan_state='pending').exists()
    if not waiting or not project.rulebook_enabled:
        return None
    return execution.enqueue(execution.of_project(project), kind=Kind, params={})


def active(project) -> bool:
    return HostWork.objects.filter(
        project=project, kind=Kind, state__in=[State.QUEUED, State.RUNNING]
    ).exists()


def _auditor(project) -> tuple[str, str]:
    """(the model the project names for the scan, its provider); ('', '') with none chosen."""
    from . import api

    model = api._scan_agent_models(project).get('auditor') or ''
    return model, catalog.provider_for(model) or ''


def waiting(work) -> str:
    """'' when this scan can run now, else what it waits for. Never a model the project did
    not name: with none chosen the unit stays queued and says so."""
    from . import agents_login, api, local_box

    project = work.project
    if not project.rulebook_enabled:
        return TURNED_OFF
    if refused := api._scan_refusal(project):
        return refused
    if not api.scan_claimable(project):
        away = not local_box.runs_here(project)
        if away and not api._credential_status_out(project).github_valid:
            return NEEDS_GITHUB
        return NEEDS_MODEL
    model, provider = _auditor(project)
    try:
        given = agents_login.for_box(execution.of_work(work), provider, renew=False, model=model)
    except ValueError as exc:
        return str(exc)
    return '' if given else NEEDS_MODEL


def claimed(work) -> None:
    ProjectRulebook.objects.filter(project=work.project).update(
        scan_state='scanning', scan_error='', updated_at=timezone.now()
    )


def spec(work) -> dict:
    """What the worker holding this unit scans, on which model, with which login."""
    from . import agents_login, branch_truth
    from .api.core_harness import NO_MODEL
    from .credresolve import github_token_for

    project, ctx = work.project, execution.of_work(work)
    model, provider = _auditor(project)
    if not provider:
        raise LookupError(NO_MODEL)
    try:
        login = agents_login.for_box(ctx, provider, work=work, model=model)
    except ValueError as exc:
        raise LookupError(str(exc)) from None
    if login is None:
        raise LookupError(NEEDS_MODEL)
    here = ctx.runs_here
    return {
        'project_id': project.id,
        'agent': {
            'model': catalog.vendor_model(model).removeprefix(catalog.ENDPOINT_PREFIX),
            'provider': login['provider'],
            'effort': '',
        },
        'login': login,
        'folder': execution.folder(ctx),
        'github_repo': '' if here else project.github_repo or '',
        'default_branch': '' if here else branch_truth.of(project),
        'github_token': '' if here else github_token_for(project) or '',
    }


def _out(**kw):
    from .schemas import WorkResultOut

    return WorkResultOut(**kw)


def on_result(work, payload):
    """A finished scan replaces the scanned layer and re-renders the export; a failed one
    leaves both as they were. The person's own layer is never touched."""
    from . import api
    from .responsive_profile import profile_from_scan
    from .rulebook import render_and_cache

    detail = dict(payload.detail or {})
    found = str(detail.get('system_md') or '').strip()
    rb = ProjectRulebook.objects.filter(project=work.project).first()
    if rb is None or not (payload.ok and found):
        error = (payload.error or NO_OUTPUT).strip()[:2000]
        ProjectRulebook.objects.filter(project=work.project).update(
            scan_state='failed', scan_error=error, updated_at=timezone.now()
        )
        kind = payload.error_kind or 'scan_failed'
        host_work.finish(work, state=State.FAILED, reason=error, error_kind=kind)
        return _out(stored=False, state=State.FAILED, reason=error)

    with transaction.atomic():
        rb.system_md = found
        rb.last_scan_commit = (payload.commit or '').strip() or rb.last_scan_commit
        rb.last_scanned_at = timezone.now()
        rb.scan_state = 'ready'
        rb.scan_error = ''
        rb.responsive_profile = profile_from_scan(found)
        rb.save(
            update_fields=[
                'system_md',
                'last_scan_commit',
                'last_scanned_at',
                'scan_state',
                'scan_error',
                'responsive_profile',
                'updated_at',
            ]
        )
        render_and_cache(rb)
    host_work.finish(
        work,
        state=State.DONE,
        reason='',
        result={'commit': rb.last_scan_commit or '', 'usage': detail.get('usage') or {}},
    )
    try:  # the scan is a model run too, and on a new project the first one
        model = _auditor(work.project)[0]
        api._vouch_from_run(work.project, ok=True, since=work.claimed_at, model=model)
    except Exception:
        log.exception('credential stamp from scan failed for project %s', work.project_id)
    return _out(stored=True, state=State.DONE)


def on_lost(work) -> None:
    """The worker holding the scan stopped answering: the scan goes back on the queue, and
    after `MAX_ATTEMPTS` it fails by name."""
    from .host_work_kinds import BOX_LOST

    host_work.finish(work, state=State.FAILED, reason=BOX_LOST, error_kind='host_lost')
    held = ProjectRulebook.objects.filter(project=work.project, scan_state='scanning')
    if work.attempt >= MAX_ATTEMPTS:
        held.update(scan_state='failed', scan_error=BOX_LOST, updated_at=timezone.now())
    elif held.update(scan_state='pending', scan_error='', updated_at=timezone.now()):
        host_work.enqueue(work.project, kind=Kind, attempt=work.attempt + 1)
