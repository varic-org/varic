"""A project's worker asking for its rulebook scan, for tests."""

from django.utils import timezone

from .. import boxes, local_box, rulebook_scan
from ..models import Project, WorkerHost


def _bearer(test, box) -> str:
    """The worker's token, minted once per test: a second mint ends what the first holds."""
    held = test.__dict__.setdefault('_scan_bearers', {})
    if box.pk not in held:
        mint = local_box.mint_local_token if box.this_computer else boxes.rotate
        held[box.pk] = mint(box)
    return held[box.pk]


def claim_scan(test, project):
    """Queue the project's waiting scan and poll as its worker: 200 with the unit, or 204."""
    project = Project.objects.select_related('box').get(pk=project.pk)
    rulebook_scan.queue(project)
    return test.client.get(
        '/api/devtools/host/next-work/?kinds=rulebook_scan&protocol=2',
        HTTP_AUTHORIZATION=f'Bearer {_bearer(test, project.box)}',
    )


def worker_seen(test, project, ago=None) -> None:
    """The project's worker is running and last asked for work `ago` back."""
    box = Project.objects.select_related('box').get(pk=project.pk).box
    _bearer(test, box)
    seen = timezone.now() - ago if ago else timezone.now()
    WorkerHost.objects.filter(pk=box.pk).update(last_seen_at=seen)
