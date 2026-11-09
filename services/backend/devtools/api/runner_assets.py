"""The runner's read path for an extension build's delivered crops (EVIDENCE_THROUGH_PLAN §7).

The only asset GET before this required `ExtensionTokenAuth` (`api_extension_assets.py`) —
the designer's own token. The RUNNER holds a `RunnerToken`, and deleting the resolver
without re-pointing the crops would have made the pictures seen by *nobody*. These two
routes are the seam the plan names: a list keyed on the ENVELOPE TICKET the runner just
claimed (`EXT-<build_id>` — the one id the runner already has; the build behind it is
found through the ticket's stream, the same `find_build_for_stream` walk `complete_job`
uses to stamp the ledger), and a byte route scoped to the token's project.

WHAT `key` MEANS: the mark each asset belongs to — `extension_ingest.entry_ref`, the ONE
name the ledger, the objective's trailers and the status poll all agree on. The walk
reuses `resolver_core.packet.declared_shot_ids` (the mark's own crop first, then per-
element target crops), which is exactly what the deleted resolver fed its model; nothing
about which pictures belong to which mark is re-derived here.

WHAT IS NEVER SERVED: an asset whose bytes never arrived (no `ExtensionAsset` row — the
packet's own delivery flag is a known liar, see `extension_shots`), one larger than
`extension_shots.MAX_SHOT_BYTES` (the same cap the resolver's reader enforced), and
anything outside the token's project — 404, never 403, per api.py's house rule.

`router` IS api.py's router, so importing this module registers the routes; api.py
imports the split modules last and that import order is the route-registration order.
"""

import logging

from django.http import FileResponse
from ninja.errors import HttpError

from .. import api
from ..api import RunnerTokenAuth
from ..extension import asset_store as extension_asset_store
from ..extension import shots as extension_shots
from ..extension import verdicts as extension_verdicts
from ..models import DevToolsTicket, ExtensionAsset
from ..schemas.runner import RunnerExtensionAssetOut, RunnerExtensionAssetsOut

router = api.router
logger = logging.getLogger('varic.devtools')


def _mark_assets(build) -> list[RunnerExtensionAssetOut]:
    """`(key, asset)` rows for every delivered, servable crop of the build's ACTIVE
    marks, in mark order, each asset listed once under the first mark that names it.
    Defensive throughout: a stored packet must never take the claim's asset fetch down —
    a packet that defeats the parser answers an empty list, and the run proceeds on the
    text evidence exactly as an image-blind harness would."""
    from resolver_core import parse_packet
    from resolver_core.packet import declared_shot_ids

    from ..extension.ingest import entry_ref

    try:
        packet = parse_packet(build.packet)
        active = {id(e) for e in packet.active_entries()}
        rows = {a.asset_id: a for a in build.assets.all()}
        out: list[RunnerExtensionAssetOut] = []
        seen: set[str] = set()
        for i, entry in enumerate(packet.entries):
            if id(entry) not in active:
                continue
            key = entry_ref(entry.entry_id, i)
            for asset_id in declared_shot_ids(entry, packet.entry_targets(entry)):
                row = rows.get(asset_id)
                if row is None or asset_id in seen:
                    continue
                if row.size > extension_shots.MAX_SHOT_BYTES:
                    # The resolver's own reader refused these; so does this rail.
                    logger.info(
                        'build %s: crop %s exceeds the %d-byte cap — not listed for the runner',
                        build.build_id,
                        asset_id,
                        extension_shots.MAX_SHOT_BYTES,
                    )
                    continue
                seen.add(asset_id)
                out.append(
                    RunnerExtensionAssetOut(
                        key=key,
                        asset_id=asset_id,
                        media_type=row.media_type,
                        size=row.size,
                        url=f'/api/devtools/runner/extension-assets/{asset_id}/',
                    )
                )
        return out
    except Exception:
        logger.exception('build %s: mark-asset listing failed — answering none', build.build_id)
        return []


@router.get('/runner/extension-assets/', response=RunnerExtensionAssetsOut, auth=RunnerTokenAuth())
def runner_extension_assets(request, ticket_id: str):
    """The crops behind ONE claimed envelope ticket, keyed by mark.

    404 for a ticket the token's project does not hold, for one on no stream, and for a
    stream no extension build ever rode — from the runner's side those are all the same
    fact: there are no pictures here.
    """
    ticket = DevToolsTicket.objects.filter(id=ticket_id, project=request.auth.project).first()
    if ticket is None or ticket.stream_id is None:
        raise HttpError(404, 'No extension build behind that ticket.')
    build = extension_verdicts.find_build_for_stream(ticket.stream_id)
    if build is None:
        raise HttpError(404, 'No extension build behind that ticket.')
    return RunnerExtensionAssetsOut(assets=_mark_assets(build))


@router.get('/runner/extension-assets/{asset_id}/', response=None, auth=RunnerTokenAuth())
def runner_extension_asset_bytes(request, asset_id: str):
    """One crop's bytes, for the runner to materialise into the worktree.

    PROJECT-SCOPED: the asset's `build.project` must be the token's project — the
    denormalized `ExtensionAsset.project` column exists precisely so the access filter
    has a direct edge — and a miss is a 404, never a 403 (the tenant boundary must not
    confirm the asset exists in somebody else's project). `asset_id` is client-minted
    and unique per BUILD, not globally; within a project the newest row wins, which is
    also the row the list route just named. Served with the SNIFFED media type and
    `nosniff`, streamed off the volume — the `get_extension_asset` posture exactly.
    """
    asset = (
        ExtensionAsset.objects.filter(project=request.auth.project, asset_id=asset_id)
        .order_by('-id')
        .first()
    )
    if asset is None or asset.size > extension_shots.MAX_SHOT_BYTES:
        raise HttpError(404, 'No such asset.')
    try:
        stream = extension_asset_store.open_stream(asset.storage_key)
    except extension_asset_store.AssetStoreError as exc:
        # A row whose file is gone is an image that is not there (R190): 404, the same
        # answer the tenant boundary gives.
        logger.error('runner asset missing on disk key=%s: %s', asset.storage_key, exc)
        raise HttpError(404, 'No such asset.')
    response = FileResponse(stream, content_type=asset.media_type)
    response['Content-Disposition'] = f'inline; filename="{asset.asset_id}"'
    response['X-Content-Type-Options'] = 'nosniff'
    return response
