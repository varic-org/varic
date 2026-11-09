"""The celery hop between "accepted" and "resolved".

Accept-then-work (memo §2.2) is only half a design until something picks the work up. The
submit handler does four cheap things and returns 202 in milliseconds; THIS is where the
twenty-minute half runs, off the request, so a designer closing the laptop at submit+1s is
a non-event.

`transaction.on_commit` is not optional here — it is the idiom `api_runner_jobs.py`
established, and for the reason it established it: the task looks the build up by id, so
enqueueing before the INSERT commits is a task that runs against a row that does not exist
yet. Committing first also means a rolled-back submit enqueues nothing at all.
"""

import logging

from celery import shared_task

logger = logging.getLogger('varic.devtools')


@shared_task
def resolve_extension_build(build_id: int):
    """Resolve one accepted build. Idempotent by CAS: `extension_arc.run_build` claims
    ACCEPTED → RUNNING conditionally, so a retried or duplicated task returns immediately
    rather than spending a second paid agent run on the same packet."""
    from ..models import ExtensionBuild
    from . import arc as extension_arc

    build = ExtensionBuild.objects.filter(pk=build_id).select_related('project').first()
    if build is None:
        # A build deleted between enqueue and pickup. Nothing to do, and nothing wrong.
        logger.info('extension build %s vanished before the resolver picked it up', build_id)
        return
    extension_arc.run_build(build)
