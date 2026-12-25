from django.db import models

from core.models import TimestampedModel


class AgentUsage(TimestampedModel):
    class PricedBy(models.TextChoices):
        HARNESS = 'harness', 'Harness'
        CATALOG = 'catalog', 'Catalog'
        NONE = 'none', 'Unpriced'
        VENDOR = 'vendor', 'Vendor'

    class Via(models.TextChoices):
        APP = 'app', 'The app'
        EXTENSION = 'extension', 'The Chrome extension'
        SLACK = 'slack', 'Slack'
        SCHEDULE = 'schedule', 'A schedule'
        WEBHOOK = 'webhook', 'A webhook'
        OTHER = 'other', 'Something else'

    agent = models.ForeignKey('Agent', on_delete=models.CASCADE, related_name='usage_rows')
    turn = models.OneToOneField('AgentTurn', null=True, on_delete=models.SET_NULL, related_name='+')
    session = models.PositiveIntegerField()
    source = models.CharField(max_length=20)
    status = models.CharField(max_length=16)
    model = models.CharField(max_length=200, blank=True, default='')
    input_tokens = models.PositiveBigIntegerField(default=0)
    cached_input_tokens = models.PositiveBigIntegerField(default=0)
    output_tokens = models.PositiveBigIntegerField(default=0)
    cost_usd = models.DecimalField(max_digits=12, decimal_places=6, null=True)
    priced_by = models.CharField(max_length=8, choices=PricedBy.choices)
    started_at = models.DateTimeField(null=True)
    ended_at = models.DateTimeField()
    duration_ms = models.PositiveIntegerField(null=True)
    #: Who started the run: a member (app, extension, or a Slack person whose email matched one),
    #: else the Slack person's name/email/id as Slack gave them. Blank for schedules and webhooks.
    invoked_by = models.ForeignKey(
        'auth.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    invoker_name = models.CharField(max_length=200, blank=True, default='')
    invoker_email = models.CharField(max_length=254, blank=True, default='')
    invoker_ref = models.CharField(max_length=64, blank=True, default='')
    #: Where the run came from: a `Via` or a channel's name; blank on an old row with no turn.
    via = models.CharField(max_length=20, blank=True, default='')

    class Meta:
        ordering = ['-ended_at']
        indexes = [
            models.Index(fields=['agent', 'ended_at'], name='agentusage_agent_ended_idx'),
            models.Index(fields=['invoked_by', 'ended_at'], name='agentusage_invoker_ended_idx'),
        ]

    def __str__(self) -> str:
        return f'usage of agent {self.agent_id} turn {self.turn_id} ({self.priced_by})'
