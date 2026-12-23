"""The extension's periodic tasks: a Build that never ended fails LOUDLY after 24h, and
crops no packet claimed are deleted.

Re-exported from `tasks`. The task names are pinned to `devtools.*`, so the beat rows keep
addressing them. Stays on the DEFAULT queue.
"""

from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from ..extension import assets as extension_assets

#: How long a build may sit unfinished before the reaper fails it.
EXTENSION_UNCLAIMED_TTL = timedelta(hours=24)


@shared_task(name='devtools.tasks.reap_stale_extension_builds')
def reap_stale_extension_builds():
    """Every 10 min (beat): fail builds that never ended within the TTL."""
    from ..extension import agent as extension_agent

    reaped = extension_agent.reap(timezone.now() - EXTENSION_UNCLAIMED_TTL)
    return f'reaped {reaped} unclaimed extension build(s)'


@shared_task(name='devtools.sweep_unclaimed_extension_assets')
def sweep_unclaimed_extension_assets():
    """Delete crops no packet ever claimed.

    A designer can crop three elements, never press Build, close the tab — and those bytes
    have nothing pointing at them and no one coming back for them.

    `build__isnull=True` IS the definition of unclaimed: `claim_for_build` sets it the
    moment a packet names the asset, so anything still null past the TTL was never named.
    Row-by-row rather than a bulk `.delete()` on purpose — the `post_delete` receiver is
    what removes the FILE, and a queryset delete fires it per instance anyway, but the loop
    keeps the count honest when one file is already gone.

    The TTL is generous (UNCLAIMED_TTL_HOURS) because the failure it guards is cheap disk
    and the failure it must NOT cause is deleting a crop out from under a designer who is
    still marking up.
    """
    from ..models import ExtensionAsset

    cutoff = timezone.now() - timedelta(hours=extension_assets.UNCLAIMED_TTL_HOURS)
    stale = ExtensionAsset.objects.filter(build__isnull=True, created_at__lt=cutoff)
    swept = 0
    for asset in stale.iterator():
        asset.delete()  # post_delete takes the file with it
        swept += 1
    return f'swept {swept} unclaimed extension asset(s)'
