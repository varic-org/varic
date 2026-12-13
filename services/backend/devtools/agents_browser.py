"""Browser installation work and owner-visible status, scoped to the agent's worker."""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from agents_core.browser import NAME, image_tag

from . import execution
from .models import HostWork, WorkerHost

PARAM = 'browser_install'
RETRY_AFTER = timedelta(minutes=5)  # a failure the owner fixed (runtime started, worker upgraded)


def enabled(agent):
    return agent.sandbox and NAME in agent.tools


def _installs(box):
    return HostWork.objects.filter(
        workspace_id=box.workspace_id,
        pinned_to=box,
        kind=HostWork.Kind.AGENTS,
        params__browser_install=image_tag(),
    ).order_by('-id')


def enqueue(agent, *, box=None, reinstall=False, retry_failed=False):
    """Queue an install unless one stands. `reinstall` (Browser just turned on) redoes a done one;
    a failed one is redone on a save (`retry_failed`) or once RETRY_AFTER has passed."""
    if not enabled(agent):
        return
    box = box or execution.of_agent(agent).box
    if box is None:
        return
    with transaction.atomic():
        WorkerHost.objects.select_for_update().get(pk=box.pk)
        latest = _installs(box).first()
        failed = latest is not None and latest.state == HostWork.State.FAILED
        if (
            latest is None
            or (reinstall and latest.state == HostWork.State.DONE)
            or (failed and (reinstall or retry_failed))
            or (failed and latest.updated_at <= timezone.now() - RETRY_AFTER)
        ):
            HostWork.objects.create(
                workspace=box.workspace,
                pinned_to=box,
                kind=HostWork.Kind.AGENTS,
                params={PARAM: image_tag()},
            )


def status(agent, box=None):
    if not enabled(agent):
        return {'state': 'disabled', 'message': ''}
    if box is None:
        box = execution.of_agent(agent).box
    if box is None:
        return {'state': 'failed', 'message': 'Choose a worker to install the browser.'}
    work = _installs(box).first()
    if work is None or work.state == HostWork.State.QUEUED:
        message = work.reason if work else ''
        return {
            'state': 'installing',
            'message': message or 'Browser installation is queued on the worker.',
        }
    if work.state == HostWork.State.RUNNING:
        return {'state': 'installing', 'message': 'Installing Playwright and Chromium.'}
    if work.state == HostWork.State.DONE:
        return {'state': 'ready', 'message': 'Browser ready.'}
    reason = work.reason or 'Browser installation stopped.'
    return {'state': 'failed', 'message': f'{reason} Save the agent to try again.'}
