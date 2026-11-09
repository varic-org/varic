import uuid

from django.db import models

from core.models import TimestampedModel

from ... import this_computer


class DevToolsConversation(TimestampedModel):
    class Visibility(models.TextChoices):
        PRIVATE = 'private', 'private'
        SHARED = 'shared', 'shared'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=255, blank=True, default='')
    model = models.CharField(max_length=100, blank=True, default='')
    compact_summary = models.TextField(blank=True, default='')
    compact_through = models.ForeignKey(
        'DevToolsMessage',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
    )
    compaction_log = models.JSONField(default=list, blank=True)
    is_deleted = models.BooleanField(default=False)
    deleted_at = models.DateTimeField(null=True, blank=True)
    pinned = models.BooleanField(default=False)
    # The AUTHOR: the only person who may post to it (`conversation_access`).
    owner = models.ForeignKey(
        'auth.User',
        on_delete=models.CASCADE,
        related_name='owned_conversations',
    )
    # A chat belongs to a workspace; a project is optional (the workspace AI Chat has none)
    # and takes its chats with it when it is deleted.
    workspace = models.ForeignKey(
        'Workspace',
        on_delete=models.CASCADE,
        related_name='conversations',
    )
    project = models.ForeignKey(
        'Project',
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='conversations',
    )
    # Private to its author until shared; a shared chat is read and copied, never continued.
    visibility = models.CharField(
        max_length=8, choices=Visibility.choices, default=Visibility.PRIVATE
    )
    # Streams: the Stream (RunSession) this conversation belongs to. NULL = General. Each
    # stream has its OWN chat history; General keeps the unassigned ones. See STREAMS_PLAN.md.
    stream = models.ForeignKey(
        'RunSession',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='conversations',
    )

    # GENERAL_CHAT_SPLIT §2: the composer's Sources picker, scoped to this conversation.
    # GENUINELY TRI-STATE, which is why it is the rulebook's nullable-JSONField exception:
    # NULL = never narrowed (every connection the project has), [] = the person unticked
    # them all (nothing is dialled and nothing about sources reaches the prompt), a list =
    # exactly those connection ids. A `default=list` could not tell "all" from "none".
    sources = models.JSONField(null=True, blank=True, default=None)

    # The desktop's landing chats synced to hosted (`chat_sync`). `client_id`: the id the
    # author's computer gave it at birth, unique per author. `cloud_id`: its hosted copy,
    # desktop only. `synced`: hosted holds its title and pin; a rename or pin here clears it.
    client_id = models.UUIDField(null=True, blank=True, db_index=True, default=uuid.uuid4)
    cloud_id = models.UUIDField(null=True, blank=True)
    synced = models.BooleanField(default=False)
    # Desktop only: the hosted workspace it belongs to and is synced under (`this_computer`).
    cloud_workspace_id = models.PositiveBigIntegerField(
        null=True, blank=True, db_index=True, default=this_computer.tag
    )
    # Deleted here, and hosted not told yet: kept until it is.
    pending_delete = models.BooleanField(default=False)

    class Meta:
        ordering = ['-created_at']
        verbose_name_plural = 'conversations'
        indexes = [
            models.Index(fields=['workspace', 'owner', '-created_at'], name='conv_ws_owner_created')
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['owner', 'client_id'],
                condition=models.Q(client_id__isnull=False),
                name='conv_owner_client_id',
            )
        ]

    def __str__(self):
        return str(self.id)

    def save(self, *args, **kwargs):
        # A project's chat belongs to the project's workspace: every creator gets that free.
        if self.workspace_id is None and self.project_id is not None:
            self.workspace_id = self.project.workspace_id
        super().save(*args, **kwargs)
