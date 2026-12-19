from django.db import models


class AgentTrigger(models.Model):
    """Something that starts a cloud agent without anyone asking: a schedule (fired by beat,
    `devtools.tasks.fire_agent_schedules`), a webhook (`/api/agents/hooks/<id>/<token>/`), or a
    Slack mention, matching message or router in a channel (`devtools/agents_slack.py`).
    The desktop's `triggers` table, for a cloud project; a webhook's token is kept only as
    `config.token_hash`."""

    class Kind(models.TextChoices):
        SCHEDULE = 'schedule', 'Schedule'
        WEBHOOK = 'webhook', 'Webhook'
        MENTION = 'mention', 'Slack mention'
        MATCH = 'match', 'Slack message match'
        ROUTER = 'router', 'Slack router'
        WATCH = 'watch', 'Slack channel watch'

    agent = models.ForeignKey('Agent', on_delete=models.CASCADE, related_name='triggers')
    kind = models.CharField(max_length=20, choices=Kind.choices)
    config = models.JSONField(default=dict, blank=True)
    enabled = models.BooleanField(default=True)
    last_fired_at = models.DateTimeField(null=True, blank=True)
    next_fire_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']
        indexes = [
            models.Index(fields=['kind', 'enabled', 'next_fire_at'], name='agenttrigger_due_idx')
        ]

    @property
    def one_chat(self) -> bool:
        """A watch that hears its whole channel in one chat, not each message in its own."""
        return self.kind == self.Kind.WATCH and not self.config.get('own_chats')

    @property
    def quiet(self) -> bool:
        """Its runs post nothing in the thread, unless someone there @mentions the bot."""
        return self.kind in (self.Kind.MATCH, self.Kind.WATCH) and bool(self.config.get('quiet'))

    def __str__(self) -> str:
        return f'{self.kind} trigger {self.pk} of agent {self.agent_id}'
