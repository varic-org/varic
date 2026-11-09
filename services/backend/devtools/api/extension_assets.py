"""Crop upload and read-back — the out-of-band half of a packet.

Two routes, one key: (`build_id`, `asset_id`). The packet declares the ids and carries no
pixels (`extension_ingest.MAX_PACKET_BYTES` is 1 MiB and rejects the whole submission over
it), so the bytes arrive here AFTER the submit that named them.

`router` IS api.py's router, so importing this module registers the routes; api.py imports
the split modules last and that import order is the route-registration order.

AUTHORIZATION IS THE SUBMIT'S, BY THE ONLY MEANS THESE ROUTES HAVE. An upload carries no
`site.origin`, so — exactly as `get_extension_build` does — the question becomes "may this
token's human reach the project this build belongs to": `Project.access_q` plus an EXPLICIT
`deleted_at__isnull=True`, because a bearer path reaches the project through a joined row
and project.py is precise that such paths carry their own guard. `.distinct()` because the
membership join is multi-valued. **404, never 403** (api.py's house rule) — a 403 would
confirm that the build exists in somebody's project, which is the tenant boundary itself.

THE BYTES ARE ON A VOLUME, NOT IN THE ROW (`extension_asset_store.py`). The write is
therefore two steps that can disagree — file then row — and the ordering plus the unwind
below is what keeps them from doing so; the read streams off disk rather than loading the
image into this process.
"""

import logging

from django.core.exceptions import RequestDataTooBig
from django.db.models import Q, Sum
from django.http import FileResponse
from ninja.errors import HttpError

from .. import api
from ..extension import asset_store as extension_asset_store
from ..extension import assets as extension_assets
from ..extension.auth import ExtensionTokenAuth
from ..extension.trace import trace
from ..models import ExtensionAsset, Project
from ..schemas import ExtensionAssetOut

router = api.router
logger = logging.getLogger('varic.devtools')


def _out(asset: ExtensionAsset) -> ExtensionAssetOut:
    # `build_id` is now '' until a packet claims this asset — the reply's job is to hand
    # back the NAME the client puts in that packet, and at that moment no build exists.
    return ExtensionAssetOut(
        build_id=asset.build.build_id if asset.build_id else '',
        asset_id=asset.asset_id,
        # THE FIELD THE CLIENT IS WAITING FOR: it flips `intent.image.delivery` from
        # 'pending_upload' to this. A resolver reading 'pending_upload' treats the image
        # as absent (services/resolver_core/packet.py), so this string is what makes a
        # captured crop count as a present one.
        delivery='delivered',
        bytes=asset.size,
        media_type=asset.media_type,
        verified=asset.verified,
        url=f'/api/devtools/extension/assets/{asset.asset_id}/',
    )


@router.post('/extension/assets/', auth=ExtensionTokenAuth(), response=ExtensionAssetOut)
def create_extension_asset(
    request,
    role: str = '',
    w: int = 0,
    h: int = 0,
    sha256: str = '',
):
    """RAW BYTES in the body, no build, and the STORE names the result.

    THE INVERSION THIS ROUTE EXISTS FOR. Uploads used to be addressed by
    `(build_id, asset_id)`: the client minted the id, declared it in the packet, submitted,
    and only THEN sent the pixels. Two things followed from that order and both were bad.
    The build was doing authorization ("is this yours?") and validation ("was this
    declared?") at once, so upload could not come first. And because dispatch fires on the
    submit's commit, an agent could claim the ticket while crops were still in flight —
    every reader treats an unarrived asset as ABSENT, so the mark reached the agent with no
    picture and it read as the agent ignoring a screenshot.

    Now the bytes exist before anything references them, and the id in a packet is PROOF
    they exist rather than a promise. There is no `pending_upload` to reconcile and no race
    to gate.

    WHAT REPLACES THE BUILD'S TWO JOBS. Authorization is the token's human (`owner`), which
    is the only fact available before a packet arrives. Validation cannot check a declared
    list that does not exist yet, so the wall is `check_unclaimed_room` — a ceiling on
    assets this user holds that no packet has claimed — plus the sweeper that reclaims them.

    Metadata rides as QUERY PARAMS so the body stays pure bytes: base64 inflates ~33%, and
    inflating the payload is the exact thing the out-of-band shape exists to avoid.

    `sha256` is still the client's claim and still optional — an `http://` page has no
    `crypto.subtle` and sends the sentinel rather than faking a hash, so an unverified
    upload is ACCEPTED and says so.
    """
    user = request.auth.user
    try:
        data = request.body
    except RequestDataTooBig:
        # DATA_UPLOAD_MAX_MEMORY_SIZE (4 MiB) raises rather than truncating; uncaught that
        # is a 500 for an oversized upload, which is the shape this route most has to avoid.
        raise HttpError(413, 'That image is too large to upload.')

    ref = {'sha256': sha256, 'role': role, 'w': w, 'h': h}
    try:
        media_type = extension_assets.check_bytes(data, ref)
    except extension_assets.AssetError as exc:
        raise HttpError(400, str(exc))

    unclaimed = ExtensionAsset.objects.filter(owner=user, build__isnull=True)
    used = unclaimed.aggregate(total=Sum('size'))['total'] or 0
    try:
        extension_assets.check_unclaimed_room(unclaimed.count(), used, len(data))
    except extension_assets.AssetError as exc:
        raise HttpError(400, str(exc))

    verified = extension_assets.verify_digest(data, sha256)
    asset_id = extension_asset_store.mint_asset_id()
    key = extension_asset_store.key_for(user.id, asset_id, media_type)
    # FILE FIRST, THEN ROW, AND UNWIND THE FILE IF THE ROW FAILS — unchanged from the old
    # route. The other order points the database at bytes that are not there yet; this
    # order's only failure mode is an orphan file, and the `except` is what stops that from
    # being a real one.
    try:
        extension_asset_store.put(key, data)
    except extension_asset_store.AssetStoreError as exc:
        logger.error('extension asset write failed key=%s: %s', key, exc)
        raise HttpError(503, 'The image could not be stored right now. Retry the upload.')
    try:
        asset = ExtensionAsset.objects.create(
            owner=user,
            asset_id=asset_id,
            role=str(role or '')[:40],
            media_type=media_type,
            storage_key=key,
            size=len(data),
            w=_int(w),
            h=_int(h),
            sha256=str(sha256 or '')[:64],
            verified=verified,
        )
    except Exception:
        extension_asset_store.delete(key)
        raise
    trace('00a', 'asset.stored', asset=asset_id, bytes=len(data), type=media_type, user=user.id)
    return _out(asset)


@router.put(
    '/extension/builds/{build_id}/assets/{asset_id}/',
    auth=ExtensionTokenAuth(),
    response=None,
)
def upload_extension_asset_gone(request, build_id: str, asset_id: str):
    """The retired upload route, kept ONLY to answer honestly.

    The extension ships as an unpacked zip with no store listing and no auto-update, so old
    installs linger and will keep calling this. Deleting the route would answer them with
    the house 404 — indistinguishable from "no such build", which is the one message
    guaranteed to send someone debugging their project setup instead of their extension
    version. 410 says the resource is gone rather than missing, and the sentence names the
    fix.
    """
    raise HttpError(
        410,
        'This Varic extension is too old to upload images: it sends them after the build, '
        'and images are now uploaded first. Download the current extension and load it '
        'again — your marks are unaffected.',
    )


def _int(value) -> int:
    """`w`/`h` come out of the OPEN payload, so they can be any JSON type and are about to
    be written to integer columns — the unpaid version of this check is a 500 (the raw-dict
    exception's stated obligation, CODEBASE_RULEBOOK API section)."""
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


@router.get('/extension/assets/{asset_id}/', auth=ExtensionTokenAuth(), response=None)
def get_extension_asset(request, asset_id: str):
    """Serve one crop's bytes, scoped exactly as the upload is.

    Served with the SNIFFED type (never the declared one) and `X-Content-Type-Options:
    nosniff`, the same posture `api_attachments.py` takes for chat attachments — these
    bytes came from a customer's page and this route answers on the app's own origin.

    WHO CAN READ THIS: the designer's extension, the DevTools UI, and any server-side
    consumer holding a token. NOT GitHub — see `extension_pr.py` for why a PR body cannot
    embed one of these.
    """
    # SCOPED TWO WAYS, because an asset now has two lives. Before a packet claims it the
    # only fact is who uploaded it; after, it belongs to a project and the project's
    # membership is the answer — the same `Project.access_q` + explicit `deleted_at` guard
    # the build routes use, so a teammate can read a crop in a build they can reach.
    # 404 for everything unreachable, never 403 (api.py's house rule).
    asset = (
        ExtensionAsset.objects.filter(asset_id=asset_id)
        .filter(
            Q(build__isnull=True, owner=request.auth.user)
            | Q(Project.access_q(request.auth.user, 'project__'), project__deleted_at__isnull=True)
        )
        .distinct()
        .first()
    )
    if asset is None:
        raise HttpError(404, 'No such asset.')
    try:
        stream = extension_asset_store.open_stream(asset.storage_key)
    except extension_asset_store.AssetStoreError as exc:
        # A row whose file is gone is an image that is not there, and R190 is explicit that
        # such a thing must read as ABSENT. 404 — the same answer this route gives for an
        # asset that was never uploaded, and the same answer the tenant boundary gives.
        logger.error('extension asset missing on disk key=%s: %s', asset.storage_key, exc)
        raise HttpError(404, 'No such asset.')
    # STREAMED, not read into memory: not materialising the whole image in the web process
    # is one of the reasons these bytes left the database. FileResponse closes the handle.
    response = FileResponse(stream, content_type=asset.media_type)
    response['Content-Disposition'] = f'inline; filename="{asset.asset_id}"'
    response['X-Content-Type-Options'] = 'nosniff'
    return response
