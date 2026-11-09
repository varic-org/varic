import uuid

from django.db import models

from core.models import TimestampedModel


class DevToolsExtractedTicket(TimestampedModel):
    """LLM-extracted ticket draft; bridge between chat extraction and formal ticket creation."""

    class Status(models.TextChoices):
        DRAFT = 'draft', 'draft'
        CONVERTED = 'converted', 'converted'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    agent = models.CharField(max_length=50, blank=True, default='')
    type = models.CharField(max_length=20, default='feature')
    title = models.CharField(max_length=200)
    what_to_do = models.TextField()
    acceptance_criteria = models.JSONField(default=list)
    prerequisites = models.JSONField(default=list)
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    created_from_conversation_id = models.CharField(max_length=36, blank=True)
    actual_ticket = models.OneToOneField(
        'DevToolsTicket',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='extracted_ticket',
    )

    class Meta:
        ordering = ['-created_at']
        verbose_name_plural = 'extracted tickets'

    def __str__(self):
        return f'[{self.status.upper()}] {self.title}'
