import uuid

from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver

from .conversation import DevToolsConversation
from .message import DevToolsMessage


class DevToolsAttachment(models.Model):
    """One chat file/image attachment, stamped to the message it was sent with.

    Mirrors the orchestrator's `attachments` table (services/orchestrator/db/__init__.py
    schema v9) field for field — same columns, same meaning, and since Phase 4 the same
    place for the bytes: ON DISK, with the row holding the key and the metadata.

    IT USED TO ARGUE FOR BYTEA, on the grounds that the cloud plane has no shared volume
    for user data and that project delete must claim the bytes. The first half stopped
    being true — a volume is mounted on every service that touches these files
    (`docker-compose*.yml`), the same way `/opt/extension-assets`
    already was — and the second half is answered below rather than dropped: the
    `post_delete` receiver at the bottom of this module deletes the FILE whenever the row
    goes, on every path including a CASCADE. That is the lesson `twinstore` taught
    (deleted 2026-09-20 with preview), whose files outlived the projects that made them.

    What bytea lost on, in `extension_asset.py`'s words and for the same reasons: every
    `pg_dump` carries every attachment, a bytea column cannot be streamed, and the primary
    database grows on a curve driven by files nobody queries.

    `storage_key` is a short RELATIVE key under one root (`devtools/chat_store.py`) — the
    plan's "row holds path + metadata", relative because an absolute path in a row breaks
    the day the mount moves. `data` REMAINS for the rows written before this, and for the
    upload path until Phase 5 moves it across; `bytes_out()` is the one reader that knows
    which of the two a row uses.

    `message` is NOT NULL by construction: an attachment exists only as part of the
    turn that sent it, which is also why there is no free-standing upload route.
    """

    class Kind(models.TextChoices):
        IMAGE = 'image', 'image'
        FILE = 'file', 'file'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # NULL for a chat with no project (the workspace AI Chat); access is the conversation's.
    project = models.ForeignKey(
        'Project', null=True, blank=True, on_delete=models.CASCADE, related_name='attachments'
    )
    conversation = models.ForeignKey(
        DevToolsConversation,
        on_delete=models.CASCADE,
        related_name='attachments',
    )
    message = models.ForeignKey(
        DevToolsMessage,
        on_delete=models.CASCADE,
        related_name='attachments',
    )
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.FILE)
    media_type = models.CharField(max_length=255, blank=True, default='')
    name = models.CharField(max_length=255, blank=True, default='')
    # EMPTY on a row whose bytes are on disk. Kept, not dropped: every attachment stored
    # before Phase 4 has its bytes here and nothing migrates them — a backfill would be a
    # loop over a bytea column on the production database to save one branch in
    # `bytes_out()`, and that branch is two lines.
    data = models.BinaryField(blank=True, default=b'')
    # The file's key under `chat_store.root()`, or '' for a legacy bytea row.
    storage_key = models.CharField(max_length=400, blank=True, default='')
    size = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']
        verbose_name_plural = 'attachments'

    def __str__(self):
        return f'{self.kind}: {self.name or self.id}'

    def bytes_out(self) -> bytes:
        """This attachment's bytes, from wherever they are.

        THE ONE READER, so no call site has to know which storage a row uses. A missing
        file raises `chat_store.ChatStoreError`, which the serve route turns into a 404 —
        a row pointing at bytes that are gone is not found, never a 500.
        """
        if self.storage_key:
            from devtools import chat_store

            return chat_store.read(self.storage_key)
        return bytes(self.data or b'')


@receiver(post_delete, sender=DevToolsAttachment, dispatch_uid='chat_attachment_file_cleanup')
def _delete_attachment_file(sender, instance, **kwargs):
    """THE FILE DIES WITH THE ROW — the half of the bytea argument that was real.

    A signal rather than a cleanup call in the API, because the delete paths are not all in
    the API: `attachment.delete()`, `message.delete()`, `conversation.delete()` and
    `project.delete()` all end here, and the last three go through Django's CASCADE
    collector where no call site of ours exists to hook.

    Registering this receiver is also precisely what stops `QuerySet.delete()` fast-deleting
    (`can_fast_delete()` is False for a model with one), so a bulk delete loads the rows and
    fires per row. That is a real cost and it is the cost of not leaking files. It does NOT
    cover raw SQL, `TRUNCATE`, or a migration that drops the table — nothing can.
    """
    if instance.storage_key:
        from devtools import chat_store

        chat_store.delete(instance.storage_key)
