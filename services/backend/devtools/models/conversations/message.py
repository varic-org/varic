import uuid

from django.db import models

from .conversation import DevToolsConversation


class DevToolsMessage(models.Model):
    class Role(models.TextChoices):
        USER = 'user', 'user'
        ASSISTANT = 'assistant', 'assistant'
        SYSTEM = 'system', 'system'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conversation = models.ForeignKey(
        DevToolsConversation,
        on_delete=models.CASCADE,
        related_name='messages',
    )
    role = models.CharField(max_length=10, choices=Role.choices)
    content = models.TextField()
    timestamp = models.DateTimeField(auto_now_add=True)
    highlighted = models.BooleanField(default=False)
    tokens_input = models.PositiveIntegerField(null=True, blank=True)
    tokens_output = models.PositiveIntegerField(null=True, blank=True)
    #: The prompt the server reported for the FIRST round of this answer (uncached + cache
    #: read + cache write): instructions, tools and history, what the next turn starts from.
    #: None where nothing was reported.
    context_tokens = models.PositiveIntegerField(null=True, blank=True)
    #: The turn's own instructions and tools, estimated: what any send carries besides history.
    prompt_overhead = models.PositiveIntegerField(null=True, blank=True)
    cost_usd = models.DecimalField(max_digits=12, decimal_places=8, null=True, blank=True)
    model_used = models.CharField(max_length=100, blank=True, null=True)
    #: The turn's SOURCES ACCOUNT (R410): which of the project's connected sources answered,
    #: which tools were withheld and why, which servers could not be reached, and what each
    #: was asked. NULL is "this turn had no sources at all" — the same sentence the ABSENT
    #: `sources` key on the done frame says — while `{'used': []}` is the other thing
    #: entirely ("the project has sources and this turn consulted none"). Stored because the
    #: done frame is gone after a refresh, and the conversation's SELECTION cannot stand in
    #: for it: a source that was selected is not a source that was consulted.
    sources = models.JSONField(null=True, blank=True, default=None)
    #: On a user message: the person pressed Stop on the reply to it, so no reply was
    #: written. Kept so a reopened chat still reads "Stopped" under the question.
    stopped = models.BooleanField(default=False)
    #: On an assistant message: every connection id its answer read, for who may see it.
    used_sources = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ['timestamp']
        verbose_name_plural = 'messages'

    def __str__(self):
        return f'{self.role}: {str(self.id)}'
