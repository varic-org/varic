"""The cloud plane's `resolver_core.seams.ShotStore`: crop bytes for the agent to look at.

WHY A STORE AND NOT THE PACKET'S OWN FLAG. A crop rides the packet as a ~200-byte
`AssetRef` and its pixels are PUT afterwards, keyed on the build the submit just created
(`capture/cropAsset.ts` — the ingest cap is 1 MiB and would reject a packet carrying
images). The client flips `intent.image.delivery` to `'delivered'` when the PUT succeeds,
but it flips it on ITS OWN in-page copy: the packet reached the server minutes earlier and
nothing ever rewrites `ExtensionBuild.packet`. So for a crop that arrived perfectly, the
stored packet says `pending_upload` forever, and every reader that trusted that field
treated a delivered screenshot as an absent one. This module asks the question of the
`ExtensionAsset` table instead, which is the only place that actually knows.

THE GRACE PERIOD, and why it is not a hack. The submit enqueues the resolver on commit and
the crops upload after the submit returns, so the two race by design. The resolver usually
wins the wait by accident — it clones a repository first — but "usually" is how a feature
becomes flaky rather than broken. `fetch` therefore waits, ONCE per build and only for an
asset the packet actually declared, up to `GRACE_SECONDS` total. A build with ten missing
crops waits the same few seconds as a build with one; a build whose uploads genuinely
failed pays that once and then answers None immediately for the rest.

WHAT IT NEVER DOES: raise. `resolve.shots_for` catches, but a store that throws on a
missing volume would still be lying about the shape of the problem — no picture is a normal
outcome (capture failed, upload failed, tab closed) and it must not read as an incident.
"""

import logging
import time

logger = logging.getLogger('varic.devtools')

# Must not exceed `extension_assets.MAX_ASSET_BYTES` — the upload cap. Read one byte past
# it so an oversized row (a cap lowered after the fact, a hand-written record) is refused
# rather than silently paid for on every turn of the loop.
MAX_SHOT_BYTES = 2 * 1024 * 1024

# The whole wait a build may spend on crops that have not landed yet. Sized against the
# upload it is waiting for — a 300KB WebP plus the round trip through the service worker —
# and NOT against how long it would be tolerable to wait, which is the mistake that turns a
# race-closer into a stall. The resolver has already spent longer than this cloning the
# repository, so in practice the crops are there and nothing waits at all.
GRACE_SECONDS = 3.0
POLL_SECONDS = 0.25

# How long after a build was created its crops could still plausibly be in flight.
#
# WITHOUT THIS the wait is spent on every build that has no pictures at all — a re-run of a
# month-old build, a packet whose captures failed, a mark that never had a crop — paying the
# full grace to re-learn something already settled. The uploads start the instant the submit
# returns, so a build older than this either has its pictures or never will.
UPLOAD_WINDOW_SECONDS = 120.0


class BuildShotStore:
    """`ShotStore` over ONE build's uploaded crops. Scoped to the build on purpose: an
    asset id is unique per build, not globally, and a store that could reach across builds
    would be one bug away from putting another tenant's screenshot in front of a model."""

    def __init__(self, build, *, grace: float | None = None, sleep=time.sleep):
        self.build = build
        # Read at construction, never captured as a default argument: a default is bound
        # when the function is DEFINED, so `mock.patch` on the constant would silently do
        # nothing and a suite that thought it had turned the wait off would still pay it.
        self._grace_left = float(GRACE_SECONDS if grace is None else grace)
        self._sleep = sleep

    def fetch(self, asset_id: str):
        from resolver_core.seams import Shot

        if not asset_id:
            return None
        row = self._row(asset_id)
        if row is None:
            row = self._wait_for(asset_id)
        if row is None:
            logger.info(
                'build %s: no bytes for crop %s — resolving this mark without a picture',
                self.build.build_id,
                asset_id,
            )
            return None
        data = self._read(row)
        if data is None:
            return None
        return Shot(asset_id=asset_id, media_type=row.media_type, data=data)

    def _row(self, asset_id: str):
        from ..models import ExtensionAsset

        return ExtensionAsset.objects.filter(build=self.build, asset_id=asset_id).first()

    def _wait_for(self, asset_id: str):
        """Spend some of the build's grace budget waiting for an upload still in flight.

        Two conditions, and both are about not waiting for something that cannot arrive:

          * the PACKET DECLARED the asset. An id that appears nowhere in the packet cannot
            be uploaded — the endpoint refuses it — so waiting is pure delay against a
            question already answered.
          * the BUILD IS YOUNG ENOUGH for an upload to still be in flight. A re-run of an
            old build, or one whose captures failed, would otherwise pay the full grace to
            re-learn something settled long ago.
        """
        from . import assets as extension_assets

        if self._grace_left <= 0 or not self._upload_could_be_in_flight():
            return None
        if extension_assets.declared_ref(self.build.packet, asset_id) is None:
            return None
        while self._grace_left > 0:
            waited = min(POLL_SECONDS, self._grace_left)
            self._sleep(waited)
            self._grace_left -= waited
            row = self._row(asset_id)
            if row is not None:
                return row
        return None

    def _upload_could_be_in_flight(self) -> bool:
        """Is this build young enough that its crops might still be arriving?

        A build with no `created_at` at all (a hand-made object in a test) counts as young:
        the wait is what such a caller is usually there to exercise, and refusing on a
        missing timestamp would make the behaviour depend on how the fixture was built.
        """
        from django.utils import timezone

        created = getattr(self.build, 'created_at', None)
        if created is None:
            return True
        return (timezone.now() - created).total_seconds() <= UPLOAD_WINDOW_SECONDS

    def _read(self, row):
        from . import asset_store as extension_asset_store

        try:
            with extension_asset_store.open_stream(row.storage_key) as handle:
                data = handle.read(MAX_SHOT_BYTES + 1)
        except extension_asset_store.AssetStoreError as exc:
            # A row whose file is gone. Operationally interesting, but for THIS mark it is
            # the same as no screenshot, and the search continues on the text evidence.
            logger.warning(
                'build %s: crop %s is recorded but unreadable (%s)',
                self.build.build_id,
                row.asset_id,
                exc,
            )
            return None
        if len(data) > MAX_SHOT_BYTES:
            logger.warning(
                'build %s: crop %s is larger than the %d-byte cap; not sending it',
                self.build.build_id,
                row.asset_id,
                MAX_SHOT_BYTES,
            )
            return None
        return data
