from django.db import models


class AgentTurn(models.Model):
    """One message to an agent and what came of it. A chat (`session`) runs one turn at a time;
    the rest wait `queued` with no box work until the one before settles."""

    class Status(models.TextChoices):
        QUEUED = 'queued', 'Queued'
        RUNNING = 'running', 'Running'
        DONE = 'done', 'Done'
        FAILED = 'failed', 'Failed'
        CANCELLED = 'cancelled', 'Cancelled'

    agent = models.ForeignKey('Agent', on_delete=models.CASCADE, related_name='turns')
    session = models.PositiveIntegerField()
    source = models.CharField(max_length=20, default='ui')
    #: The person who sent it; NULL when nobody did (a trigger, a schedule). Usage is per person.
    sent_by = models.ForeignKey(
        'auth.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    prompt = models.TextField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED)
    final_text = models.TextField(blank=True, default='')
    error = models.TextField(null=True, blank=True)
    #: The model / effort / tools this turn ran with (the message box sets them per chat).
    settings = models.JSONField(default=dict, blank=True)
    #: Tokens used: {input, cached, output, cost?}; `input` includes `cached`.
    usage = models.JSONField(default=dict, blank=True)
    #: The message the model is writing, before it is a step.
    live = models.TextField(blank=True, default='')
    #: The box work running it. SET_NULL: the turn outlives the queue's row.
    work = models.ForeignKey(
        'HostWork', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    #: What started it when nobody did: a schedule or a webhook, and how that reads.
    trigger = models.ForeignKey(
        'AgentTrigger', null=True, blank=True, on_delete=models.SET_NULL, related_name='turns'
    )
    origin = models.CharField(max_length=200, blank=True, default='')
    #: Where to post the answer: a Slack thread {project_id, channel, thread_ts}, or {}.
    reply_to = models.JSONField(default=dict, blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['id']
        indexes = [models.Index(fields=['agent', 'session', 'id'], name='agentturn_chat_idx')]

    def __str__(self) -> str:
        return f'turn {self.pk} of agent {self.agent_id} ({self.status})'
