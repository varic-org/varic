"""A build's own state: the claim, the finish, and how its packet's marks map to pages.

Every mark has a ledger row (`ExtensionVerdict`) that ends as `placed`, a stated "could
not place", or `no_outcome` when the run finished without reporting it. There is no quiet
state.
"""

import logging

from django.utils import timezone

from ..models import ExtensionBuild
from . import pr as extension_pr
from .ingest import entry_ref

logger = logging.getLogger('varic.devtools')


def _claim(build) -> bool:
    """ACCEPTED -> RUNNING as a conditional UPDATE. 0 rows ⇒ somebody else has it, and a
    second agent run on the same packet is a second PAID run, not a duplicate row."""
    return bool(
        ExtensionBuild.objects.filter(pk=build.pk, status=ExtensionBuild.Status.ACCEPTED).update(
            status=ExtensionBuild.Status.RUNNING, updated_at=timezone.now()
        )
    )


def _finish(build, status, reason: str = '') -> None:
    build.status = status
    build.failure_reason = reason
    build.pr_body = extension_pr.body_of(build)
    build.save(update_fields=['status', 'failure_reason', 'pr_body', 'updated_at'])


def _routes_of(build) -> list:
    """Every page this build covers, in packet order.

    A build spans one ORIGIN and may span several PAGES of it: the designer marks up
    /pricing, walks to /demo in the same tab and marks again. Both ride one build,
    because one build is one branch and one pull request.
    """
    return list(build.routes or []) or [{}]


def _page_by_entry(build, packet) -> dict:
    """The PATH each mark was made on, keyed by the ENTRY OBJECT.

    Built from `build.routes`, which the ingest computed by grouping entries on their own
    `page.path`. A mark the routes do not mention gets '' rather than a wrong page: naming
    the page the SESSION started on would be a confident lie, which is the exact bug that
    made marks stamp their own page in the first place.

    KEYED BY IDENTITY, not by `entry_id`, and that is not style. The routes name an entry
    the ingest's way (`extension_ingest.entry_ref`) and the packet parser names the same
    entry `''` whenever the client sent no usable id, so a lookup on `entry.entry_id`
    misses exactly the marks this arc was already losing. Position is the only thing the
    two ends still share; two nameless entries are equal dataclasses, so the key has to
    be the object.
    """
    by_ref = {}
    for route in _routes_of(build):
        path = route.get('path') or ''
        for entry_id in route.get('entry_ids') or []:
            by_ref[str(entry_id)] = path
    return {
        id(entry): by_ref.get(entry_ref(entry.entry_id, i), '')
        for i, entry in enumerate(packet.entries)
    }


def _route_by_entry(build, packet) -> dict:
    """`id(entry)` -> route_id, the same way `_page_by_entry` finds the path."""
    by_ref = {}
    for route in _routes_of(build):
        route_id = route.get('route_id') or ''
        for entry_id in route.get('entry_ids') or []:
            by_ref[str(entry_id)] = route_id
    return {
        id(entry): by_ref.get(entry_ref(entry.entry_id, i), '')
        for i, entry in enumerate(packet.entries)
    }


def _packet_of(build):
    from resolver_core import parse_packet

    return parse_packet(build.packet)


def claim(build) -> bool:
    """ACCEPTED -> RUNNING, once."""
    if not _claim(build):
        return False
    build.refresh_from_db()
    return True
