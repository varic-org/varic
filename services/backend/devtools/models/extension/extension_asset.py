from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver

from core.models import TimestampedModel
from devtools.extension import asset_store as extension_asset_store


class ExtensionAsset(TimestampedModel):
    """The pixels a packet only REFERENCES (plan §5.5, `capture/cropAsset.ts`).

    A crop rides the packet as an `AssetRef` — id, media type, dimensions, byte count,
    digest, ~200 bytes — and the bytes arrive here, out of band, because
    `extension_ingest.MAX_PACKET_BYTES` is 1 MiB and rejects the WHOLE submission over
    it. Two base64 crops would fail an otherwise perfect build.

    A KEY, NOT THE BYTES. This column held a `BinaryField` and its docstring argued for
    bytea on the grounds that the cloud plane has no shared volume and that an FK CASCADE
    claims bytes for free. That argument is superseded — the volume is now mounted on
    every service that reads or writes crops (`docker-compose*.yml`), and bytea loses on
    three counts that do not go away with a cap:

      * every `pg_dump` carries every screenshot, so backup and restore time is driven by
        pixels nobody queries;
      * bytea cannot be streamed — serving one crop materialises the whole image in the
        web process before a byte reaches the socket;
      * the primary database grows on a screenshot curve, and the primary database is the
        most expensive and least elastic thing we run.

    So `storage_key` holds a short RELATIVE path (`extension_asset_store.key_for`) and the
    bytes live under a single root constant. Relative because an absolute path in a row
    breaks the day the mount moves, and because a relative key IS an S3 object key: the
    move to object storage rewrites `extension_asset_store` and touches nothing else.

    The CASCADE argument was the real one and it is answered below, not dropped: the
    `post_delete` receiver at the bottom of this module deletes the FILE whenever the row
    goes. The precedent this is written against, not the one it follows, was `twinstore`
    (deleted 2026-09-20 with preview): its files outlived the projects that made them.

    `media_type` is the SNIFFED type, never the declared one: these bytes came from a
    customer's page, through a browser, and are served back on our own origin.
    """

    # NULL until the packet that references this asset lands. Evidence now exists BEFORE
    # the thing that depends on it: bytes are uploaded first, the store names them, and the
    # packet carries names that are already real. An asset id in a packet is therefore PROOF
    # the pixels exist, not a promise that they might — which is what deleted the
    # `pending_upload` state and the race that came with it (an agent could claim a ticket
    # while crops were still in flight, and the mark was described as having no picture).
    build = models.ForeignKey(
        'ExtensionBuild', on_delete=models.CASCADE, related_name='assets', null=True, blank=True
    )
    # Also NULL until ingest: the project is resolved from the packet's ORIGIN, which has
    # not arrived yet at upload time. Denormalized once known so the CASCADE and the access
    # filter both have a direct edge.
    project = models.ForeignKey(
        'Project',
        on_delete=models.CASCADE,
        related_name='extension_assets',
        null=True,
        blank=True,
    )
    # WHO UPLOADED IT — the authorization anchor, and the only one available at upload time.
    # The build used to be it (`_build_or_404` answered "is this yours?"), which is precisely
    # why upload could not come first. Also what the orphan sweeper counts against.
    owner = models.ForeignKey(
        'auth.User', on_delete=models.CASCADE, related_name='extension_assets'
    )
    # SERVER-minted. The client used to be the namer and declared an id the server later had
    # to reconcile; now the store names the bytes it actually holds, so a name cannot refer
    # to something that was never uploaded. Globally unique, hence unguessable.
    asset_id = models.CharField(max_length=128, unique=True)
    role = models.CharField(max_length=40, blank=True, default='')
    media_type = models.CharField(max_length=60)
    # The ONLY pointer to the bytes. Relative to `extension_asset_store.root()`; never an
    # absolute path, never bytes. Blank only for a row mid-write that never committed.
    storage_key = models.CharField(max_length=400, blank=True, default='')
    size = models.PositiveIntegerField(default=0)
    w = models.IntegerField(default=0)
    h = models.IntegerField(default=0)
    # The client's declared digest, or the literal `unavailable:no-subtle-crypto` — an
    # http:// page has no `crypto.subtle` and says so rather than faking a hash. Stored
    # as received so "was this verified?" is answerable after the fact.
    sha256 = models.CharField(max_length=64, blank=True, default='')
    verified = models.BooleanField(default=False)

    class Meta:
        ordering = ['id']
        indexes = [
            # The orphan sweeper's query: uploaded, never referenced, older than the TTL.
            models.Index(fields=['build', 'created_at'], name='ext_asset_unclaimed_idx'),
        ]

    def __str__(self):
        return f'{self.asset_id} ({self.media_type}, {self.size}B)'


@receiver(post_delete, sender=ExtensionAsset, dispatch_uid='extension_asset_file_cleanup')
def _delete_asset_file(sender, instance, **kwargs):
    """THE FILE DIES WITH THE ROW. This is the defect `twinstore` had and this table does
    not: a DB CASCADE claims rows, never bytes, so without this receiver a deleted project
    would leave its screenshots on the volume forever.

    A signal rather than an explicit cleanup call in the API, because the delete paths are
    not all in the API: `asset.delete()`, `build.delete()` and `project.delete()` all end
    here, and the last two go through Django's CASCADE collector, where no call site of
    ours exists to hook. One receiver covers all three.

    BULK vs INSTANCE, honestly: `QuerySet.delete()` normally FAST-DELETES — one SQL
    statement, no signals — but Django's `can_fast_delete()` returns False for any model
    with a `post_delete` receiver, so registering this one is precisely what makes bulk
    deletes load the instances and fire per-row. That is a real cost (a 10k-row delete is
    now 10k unlinks) and it is the cost of not leaking files. What this does NOT cover:
    raw SQL, `TRUNCATE`, a database-level `ON DELETE CASCADE` added outside Django, and a
    migration that drops the table. Those orphan files, and there is no signal that can
    save them — a sweeper over the volume would be the answer if it ever matters.
    """
    extension_asset_store.delete(instance.storage_key)
