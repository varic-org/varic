"""The worker-box lease reclaim. A box that goes away leaves a NAMED failure, not a spinner.

It runs on the CONTROL PLANE, which is the one place with a broker -- which is why celery is
right here and wrong for the capture itself: a user's box cannot reach a compose-internal
redis, and never could.

The logic is `devtools.host_work.reclaim`, not a body here, because the route module refuses
the same things and the two must not drift. Routed to the `provisioning` queue
(`reclaim_stale_scans`'s precedent) and given its beat row by migration 0126 -- a schedule
that has to be added by hand on every deployment is a schedule that is missing on one.

Re-exported from `tasks`; the `name=` pin is load-bearing (see that package's docstring).
"""

import logging

from celery import shared_task

logger = logging.getLogger('varic.devtools')


@shared_task(name='devtools.tasks.reclaim_stale_work')
def reclaim_stale_work():
    """Two clauses. An expired RUNNING lease becomes `failed: host_lost`; a QUEUED unit with
    no live box is NAMED and stays queued.

    The second is the one that is easy to leave out and is the whole reason this exists:
    `reclaim_stale_scans` can only ever rescue a row that was already claimed, so two live
    cloud projects sat at `pending` with an empty error for two days while the page said
    "Rescanning…". Queued-and-unclaimable gets a name here or we ship that bug again with a
    new spelling.
    """
    from devtools import host_work

    counts = host_work.reclaim()
    if any(counts.values()):
        logger.info(
            '[devtools] reclaim_stale_work: %s lost, %s named no_host, %s cleared',
            counts['host_lost'],
            counts['no_host'],
            counts['cleared'],
        )
    return counts
